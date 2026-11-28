"""PostgreSQL persistence and atomic job transitions. Membership stays in Keycloak."""

import json
import secrets
from hashlib import sha256
from importlib.metadata import distribution, version
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


def engine_revision():
    direct = distribution("ontoreview").read_text("direct_url.json")
    if direct:
        commit = json.loads(direct).get("vcs_info", {}).get("commit_id")
        if commit:
            return commit
    return "version:" + version("ontoreview")


class QueueFull(Exception):
    pass


class Database:
    def __init__(self, url):
        self.pool = ConnectionPool(
            url, min_size=1, max_size=5, open=False, kwargs={"row_factory": dict_row}
        )

    def open(self):
        self.pool.open(wait=True)

    def close(self):
        self.pool.close()

    def migrate(self):
        with self.pool.connection() as c:
            c.execute("SELECT pg_advisory_xact_lock(711382930)")
            c.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz DEFAULT now())"
            )
            for p in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
                if not c.execute(
                    "SELECT 1 FROM schema_migrations WHERE name=%s", (p.name,)
                ).fetchone():
                    c.execute(p.read_text())
                    c.execute("INSERT INTO schema_migrations(name) VALUES (%s)", (p.name,))

    def session(self, token, origin):
        if not token:
            return None
        with self.pool.connection() as c:
            return c.execute(
                "SELECT issuer,subject,name,email FROM sessions WHERE token_hash=%s AND origin=%s AND expires_at>now()",
                (sha256(token.encode()).hexdigest(), origin),
            ).fetchone()

    def create_session(self, issuer, subject, name, email, origin, seconds):
        token = secrets.token_urlsafe(32)
        with self.pool.connection() as c:
            c.execute(
                "INSERT INTO sessions(token_hash,issuer,subject,name,email,origin,expires_at) VALUES (%s,%s,%s,%s,%s,%s,now() + %s * interval '1 second')",
                (sha256(token.encode()).hexdigest(), issuer, subject, name, email, origin, seconds),
            )
        return token

    def delete_session(self, token):
        with self.pool.connection() as c:
            c.execute(
                "DELETE FROM sessions WHERE token_hash=%s", (sha256(token.encode()).hexdigest(),)
            )

    def workspace(self, issuer, *, subject=None, organisation=None, name="Personal workspace"):
        kind = "personal" if subject else "organisation"
        ident = uuid5(NAMESPACE_URL, json.dumps([issuer, kind, subject or organisation]))
        with self.pool.connection() as c:
            return c.execute(
                "INSERT INTO workspaces(id,kind,issuer,subject,organisation_id,name) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO UPDATE SET name=excluded.name RETURNING *",
                (ident, kind, issuer, subject, organisation, name),
            ).fetchone()

    def get_workspace(self, ident):
        with self.pool.connection() as c:
            return c.execute("SELECT * FROM workspaces WHERE id=%s", (ident,)).fetchone()

    def new_job(
        self, workspace, subject, filename, workspace_limit, queue_limit=100, profile="rules"
    ):
        ident = uuid4()
        key = f"workspaces/{workspace}/jobs/{ident}/input{Path(filename).suffix.lower()}"
        with self.pool.connection() as c:
            # Serialise quota checks across all API replicas.
            c.execute("SELECT pg_advisory_xact_lock(711382931)")
            if (
                c.execute(
                    "SELECT count(*) AS n FROM jobs WHERE state IN ('uploading','queued','running')"
                ).fetchone()["n"]
                >= queue_limit
            ):
                raise QueueFull()
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (str(workspace),))
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,1))", (subject,))
            count = c.execute(
                "SELECT count(*) AS n FROM jobs WHERE workspace_id=%s AND state IN ('uploading','queued','running')",
                (workspace,),
            ).fetchone()["n"]
            active = c.execute(
                "SELECT 1 FROM jobs WHERE created_by=%s AND state IN ('uploading','queued','running')",
                (subject,),
            ).fetchone()
            if active or count >= workspace_limit:
                raise QueueFull()
            return c.execute(
                "INSERT INTO jobs(id,workspace_id,created_by,state,original_name,source_key,engine_revision,profile) VALUES (%s,%s,%s,'uploading',%s,%s,%s,%s) RETURNING *",
                (ident, workspace, subject, filename, key, engine_revision(), profile),
            ).fetchone()

    def enqueue(self, ident, size, digest):
        with self.pool.connection() as c:
            return c.execute(
                "UPDATE jobs SET state='queued',source_bytes=%s,source_sha256=%s WHERE id=%s AND state='uploading' RETURNING *",
                (size, digest, ident),
            ).fetchone()

    def upload_failed(self, ident):
        with self.pool.connection() as c:
            c.execute(
                "UPDATE jobs SET state='failed',error_code='upload_failed',finished_at=now() WHERE id=%s AND state='uploading'",
                (ident,),
            )

    def history(self, workspace, limit=50, before=None):
        with self.pool.connection() as c:
            return c.execute(
                "SELECT * FROM jobs WHERE workspace_id=%s AND state!='deleting' AND (%s::timestamptz IS NULL OR created_at<%s::timestamptz) ORDER BY created_at DESC LIMIT %s",
                (workspace, before, before, limit),
            ).fetchall()

    def job(self, workspace, ident):
        with self.pool.connection() as c:
            return c.execute(
                "SELECT * FROM jobs WHERE workspace_id=%s AND id=%s AND state!='deleting'",
                (workspace, ident),
            ).fetchone()

    def claim(self, seconds=300):
        with self.pool.connection() as c:
            return c.execute(
                """WITH next AS (
                SELECT id FROM jobs WHERE state='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1
            ) UPDATE jobs SET state='running',started_at=now(),lease_token=%s,
                lease_until=now()+%s*interval '1 second' FROM next WHERE jobs.id=next.id RETURNING jobs.*""",
                (uuid4(), seconds),
            ).fetchone()

    def complete(self, ident, lease, result_key, summary):
        with self.pool.connection() as c:
            return (
                c.execute(
                    "UPDATE jobs SET state='completed',result_key=%s,summary=%s,finished_at=now(),lease_until=NULL WHERE id=%s AND state='running' AND lease_token=%s AND lease_until>now() RETURNING id",
                    (result_key, Jsonb(summary), ident, lease),
                ).fetchone()
                is not None
            )

    def record_result_key(self, ident, lease, key):
        with self.pool.connection() as c:
            return (
                c.execute(
                    "UPDATE jobs SET result_key=%s WHERE id=%s AND state='running' AND lease_token=%s AND lease_until>now() RETURNING id",
                    (key, ident, lease),
                ).fetchone()
                is not None
            )

    def fail(self, ident, lease, code):
        with self.pool.connection() as c:
            c.execute(
                "UPDATE jobs SET state='failed',error_code=%s,finished_at=now(),lease_until=NULL WHERE id=%s AND state='running' AND lease_token=%s",
                (code, ident, lease),
            )

    def recover_expired(self):
        with self.pool.connection() as c:
            c.execute(
                "UPDATE jobs SET state='failed',error_code='worker_timeout',finished_at=now() WHERE state='running' AND lease_until<now()"
            )
            c.execute(
                "UPDATE jobs SET state='failed',error_code='upload_interrupted',finished_at=now() WHERE state='uploading' AND created_at<now()-interval '15 minutes'"
            )
            c.execute("DELETE FROM sessions WHERE expires_at<now()")

    def begin_delete(self, workspace, ident):
        with self.pool.connection() as c:
            return c.execute(
                "UPDATE jobs SET state='deleting' WHERE workspace_id=%s AND id=%s AND state IN ('queued','completed','failed','cancelled','deleting') RETURNING *",
                (workspace, ident),
            ).fetchone()

    def finish_delete(self, ident):
        with self.pool.connection() as c:
            c.execute("DELETE FROM jobs WHERE id=%s AND state='deleting'", (ident,))
