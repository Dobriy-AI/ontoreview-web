"""PostgreSQL persistence and atomic job transitions. Membership stays in Keycloak."""

import json
import secrets
from contextlib import nullcontext
from hashlib import sha256
from importlib.metadata import distribution, version
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

GUEST_ISSUER = "urn:ontoreview:guest"


def engine_revision():
    direct = distribution("ontoreview").read_text("direct_url.json")
    if direct:
        commit = json.loads(direct).get("vcs_info", {}).get("commit_id")
        if commit:
            return commit
    return "version:" + version("ontoreview")


class ReviewConflict(Exception):
    pass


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

    def draft_allowance(self, user, settings, *, reserve=False, needed=1, connection=None):
        """One account across both domains and every workspace, with a service ceiling."""
        account = sha256((user["issuer"] + "\0" + user["subject"]).encode()).hexdigest()
        with self.pool.connection() if connection is None else nullcontext(connection) as c:
            if reserve:
                # A short transaction across replicas. Never hold a lock over network I/O.
                c.execute("SELECT pg_advisory_xact_lock(711382932)")
            today = c.execute(
                "SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date AS day"
            ).fetchone()["day"]
            if reserve:
                c.execute("DELETE FROM draft_usage WHERE day < %s", (today,))
            usage = c.execute(
                """SELECT coalesce(sum(attempts),0) AS total,
                   coalesce(sum(attempts) FILTER (WHERE account=%s),0) AS personal
                   FROM draft_usage WHERE day=%s""",
                (account, today),
            ).fetchone()
            remaining = max(
                0,
                min(
                    settings.draft_daily_limit - usage["personal"],
                    settings.draft_site_limit - usage["total"],
                ),
            )
            if reserve:
                if remaining < needed:
                    raise QueueFull
                c.execute(
                    """INSERT INTO draft_usage(day,account,attempts) VALUES(%s,%s,1)
                       ON CONFLICT(day,account) DO UPDATE SET attempts=draft_usage.attempts+1""",
                    (today, account),
                )
                remaining -= 1
            return remaining

    def session(self, token, origin):
        if not token:
            return None
        with self.pool.connection() as c:
            return c.execute(
                "SELECT issuer,subject,name,email,is_guest,expires_at FROM sessions WHERE token_hash=%s AND origin=%s AND expires_at>now()",
                (sha256(token.encode()).hexdigest(), origin),
            ).fetchone()

    def create_session(self, issuer, subject, name, email, origin, seconds, *, previous_token=None):
        token = secrets.token_urlsafe(32)
        with self.pool.connection() as c:
            if previous_token:
                # The verified OIDC callback may retain this browser's unexpired guest work.
                # Use the same quota lock as uploads and cleanup to make transfer atomic.
                c.execute("SELECT pg_advisory_xact_lock(711382931)")
                previous = c.execute(
                    "SELECT * FROM sessions WHERE token_hash=%s AND origin=%s AND expires_at>now() FOR UPDATE",
                    (sha256(previous_token.encode()).hexdigest(), origin),
                ).fetchone()
                if previous and previous["is_guest"]:
                    guest = c.execute(
                        "SELECT * FROM workspaces WHERE issuer=%s AND subject=%s AND kind='guest' AND expires_at>now() FOR UPDATE",
                        (previous["issuer"], previous["subject"]),
                    ).fetchone()
                    if guest:
                        personal_id = uuid5(
                            NAMESPACE_URL, json.dumps([issuer, "personal", subject])
                        )
                        c.execute(
                            "INSERT INTO workspaces(id,kind,issuer,subject,name) VALUES (%s,'personal',%s,%s,'Personal workspace') ON CONFLICT (id) DO NOTHING",
                            (personal_id, issuer, subject),
                        )
                        c.execute(
                            """UPDATE review_progress SET reviewer=%s
                               WHERE reviewer=%s AND job_id IN
                               (SELECT id FROM jobs WHERE workspace_id=%s)""",
                            (subject, guest["subject"], guest["id"]),
                        )
                        c.execute(
                            """INSERT INTO review_ignores
                               SELECT %s,%s,ontology,fingerprint FROM review_ignores
                               WHERE workspace_id=%s AND reviewer=%s ON CONFLICT DO NOTHING""",
                            (personal_id, subject, guest["id"], guest["subject"]),
                        )
                        c.execute(
                            """UPDATE pages_publications SET publisher=%s
                               WHERE publisher=%s AND job_id IN
                               (SELECT id FROM jobs WHERE workspace_id=%s)""",
                            (subject, guest["subject"], guest["id"]),
                        )
                        # Keep original creator and storage keys so active workers can finish.
                        c.execute(
                            "UPDATE jobs SET workspace_id=%s WHERE workspace_id=%s",
                            (personal_id, guest["id"]),
                        )
                        c.execute("DELETE FROM workspaces WHERE id=%s", (guest["id"],))
                c.execute(
                    "DELETE FROM sessions WHERE token_hash=%s AND origin=%s",
                    (sha256(previous_token.encode()).hexdigest(), origin),
                )
            c.execute(
                "INSERT INTO sessions(token_hash,issuer,subject,name,email,origin,expires_at) VALUES (%s,%s,%s,%s,%s,%s,now() + %s * interval '1 second')",
                (sha256(token.encode()).hexdigest(), issuer, subject, name, email, origin, seconds),
            )
        return token

    def create_guest(self, origin, seconds, limit):
        token, subject = secrets.token_urlsafe(32), str(uuid4())
        with self.pool.connection() as c:
            c.execute("SELECT pg_advisory_xact_lock(711382931)")
            # Include expired workspaces still awaiting cleanup to bound temporary storage.
            if (
                c.execute("SELECT count(*) AS n FROM workspaces WHERE kind='guest'").fetchone()["n"]
                >= limit
            ):
                raise QueueFull()
            c.execute(
                "INSERT INTO workspaces(id,kind,issuer,subject,name,expires_at) VALUES (%s,'guest',%s,%s,'Guest workspace',now()+%s*interval '1 second')",
                (uuid4(), GUEST_ISSUER, subject, seconds),
            )
            c.execute(
                "INSERT INTO sessions(token_hash,issuer,subject,name,origin,expires_at,is_guest) VALUES (%s,%s,%s,'Guest',%s,now()+%s*interval '1 second',true)",
                (sha256(token.encode()).hexdigest(), GUEST_ISSUER, subject, origin, seconds),
            )
        return token

    def guest_workspace(self, subject):
        with self.pool.connection() as c:
            return c.execute(
                "SELECT * FROM workspaces WHERE kind='guest' AND issuer=%s AND subject=%s AND expires_at>now()",
                (GUEST_ISSUER, subject),
            ).fetchone()

    def end_guest(self, subject):
        with self.pool.connection() as c:
            c.execute(
                "UPDATE workspaces SET expires_at=now() WHERE kind='guest' AND issuer=%s AND subject=%s",
                (GUEST_ISSUER, subject),
            )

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
        self,
        workspace,
        subject,
        filename,
        workspace_limit,
        queue_limit=100,
        profile="rules",
        *,
        options=None,
        review=None,
        guest_active_limit=4,
        guest_job_limit=12,
    ):
        ident = uuid4()
        key = f"workspaces/{workspace}/jobs/{ident}/input{Path(filename).suffix.lower()}"
        with self.pool.connection() as c:
            # Serialise quota checks across all API replicas.
            c.execute("SELECT pg_advisory_xact_lock(711382931)")
            owner = c.execute(
                "SELECT * FROM workspaces WHERE id=%s FOR UPDATE", (workspace,)
            ).fetchone()
            if not owner:
                raise QueueFull()
            if owner["kind"] == "guest":
                available = c.execute(
                    "SELECT 1 FROM workspaces WHERE id=%s AND expires_at>now()", (workspace,)
                ).fetchone()
                guest_active = c.execute(
                    "SELECT count(*) AS n FROM jobs j JOIN workspaces w ON w.id=j.workspace_id WHERE w.kind='guest' AND j.state IN ('uploading','queued','running')"
                ).fetchone()["n"]
                guest_total = c.execute(
                    "SELECT count(*) AS n FROM jobs WHERE workspace_id=%s", (workspace,)
                ).fetchone()["n"]
                if (
                    not available
                    or guest_active >= guest_active_limit
                    or guest_total >= guest_job_limit
                ):
                    raise QueueFull()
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
                "SELECT 1 FROM jobs WHERE (created_by=%s OR workspace_id IN (SELECT id FROM workspaces WHERE kind='personal' AND subject=%s)) AND state IN ('uploading','queued','running')",
                (subject, subject),
            ).fetchone()
            if active or count >= workspace_limit:
                raise QueueFull()
            job = c.execute(
                "INSERT INTO jobs(id,workspace_id,created_by,state,original_name,source_key,engine_revision,profile,options) VALUES (%s,%s,%s,'uploading',%s,%s,%s,%s,%s) RETURNING *",
                (
                    ident,
                    workspace,
                    subject,
                    filename,
                    key,
                    engine_revision(),
                    profile,
                    Jsonb(options or {}),
                ),
            ).fetchone()

            if review:
                source, version = review
                # Bind publication in the same transaction as the queue reservation.
                if not c.execute(
                    """UPDATE review_progress p SET submitted_job=%s
                    FROM jobs j WHERE p.job_id=j.id AND j.workspace_id=%s AND j.id=%s
                    AND j.state='completed' AND p.reviewer=%s AND p.version=%s AND NOT p.finished
                    AND p.engine_revision=j.engine_revision AND p.source_sha256=j.source_sha256""",
                    (ident, workspace, source, subject, version),
                ).rowcount:
                    raise ReviewConflict()
            return job

    def enqueue(self, ident, size, digest):
        with self.pool.connection() as c:
            return c.execute(
                "UPDATE jobs SET state='queued',source_bytes=%s,source_sha256=%s WHERE id=%s AND state='uploading' RETURNING *",
                (size, digest, ident),
            ).fetchone()

    def upload_failed(self, ident):
        with self.pool.connection() as c:
            c.execute(
                "UPDATE jobs SET state='failed',options=options-'fixes',error_code='upload_failed',finished_at=now() WHERE id=%s AND state='uploading'",
                (ident,),
            )

    def history(self, workspace, limit=50, before=None, reviewer=None):
        with self.pool.connection() as c:
            return c.execute(
                """SELECT j.*, EXISTS (SELECT 1 FROM review_progress p
                    WHERE p.job_id=j.id AND p.reviewer=%s AND NOT p.finished)
                    OR EXISTS (SELECT 1 FROM draft_candidates d WHERE d.job_id=j.id
                    AND d.reviewer=%s AND d.candidate IS NOT NULL) AS review_in_progress,
                   (SELECT jsonb_build_object('repository',repository,'branch',branch,
                     'revision',revision,'status',status) FROM pages_publications
                     WHERE job_id=j.id AND publisher=%s ORDER BY updated_at DESC LIMIT 1)
                     AS publication
                   FROM jobs j WHERE workspace_id=%s AND state!='deleting'
                   AND (%s::timestamptz IS NULL OR created_at<%s::timestamptz)
                   ORDER BY created_at DESC LIMIT %s""",
                (reviewer, reviewer, reviewer, workspace, before, before, limit),
            ).fetchall()

    def publications(self, workspace, job, publisher, receipt=None):
        with self.pool.connection() as c:
            if receipt:
                if not c.execute(
                    "SELECT 1 FROM jobs WHERE workspace_id=%s AND id=%s AND state='completed' FOR UPDATE",
                    (workspace, job),
                ).fetchone():
                    raise ReviewConflict
                c.execute(
                    """INSERT INTO pages_publications
                       (job_id,publisher,repository,branch,revision,status)
                       VALUES (%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (job_id,publisher,repository,branch,revision)
                       DO UPDATE SET status=EXCLUDED.status,updated_at=now()""",
                    (
                        job,
                        publisher,
                        receipt.repository,
                        receipt.branch,
                        receipt.revision,
                        receipt.status,
                    ),
                )
                c.execute(
                    """DELETE FROM pages_publications WHERE ctid IN
                       (SELECT ctid FROM pages_publications WHERE job_id=%s AND publisher=%s
                       ORDER BY updated_at DESC OFFSET 20)""",
                    (job, publisher),
                )
            return c.execute(
                """SELECT repository,branch,revision,status,updated_at
                   FROM pages_publications p JOIN jobs j ON j.id=p.job_id
                   WHERE p.job_id=%s AND j.workspace_id=%s AND publisher=%s
                   ORDER BY updated_at DESC LIMIT 20""",
                (job, workspace, publisher),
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
                SELECT j.id FROM jobs j JOIN workspaces w ON w.id=j.workspace_id
                WHERE state='queued' AND (w.expires_at IS NULL OR w.expires_at>now())
                ORDER BY j.created_at FOR UPDATE OF j SKIP LOCKED LIMIT 1
            ) UPDATE jobs SET state='running',started_at=now(),lease_token=%s,
                lease_until=now()+%s*interval '1 second' FROM next WHERE jobs.id=next.id RETURNING jobs.*""",
                (uuid4(), seconds),
            ).fetchone()

    def complete(self, ident, lease, result_key, summary, *, revision_saved=False):
        with self.pool.connection() as c:
            published = (
                c.execute(
                    "UPDATE jobs SET state='completed',options=options-'fixes',result_key=%s,summary=%s,finished_at=now(),lease_until=NULL WHERE id=%s AND state='running' AND lease_token=%s AND lease_until>now() RETURNING id",
                    (result_key, Jsonb(summary), ident, lease),
                ).fetchone()
                is not None
            )

            if published and revision_saved:
                # A newer edit detaches submitted_job. Never erase work made during a build.
                c.execute(
                    """UPDATE review_progress SET finished=true,version=version+1,
                       entries='{}',last_edited=NULL,updated_at=now() WHERE submitted_job=%s""",
                    (ident,),
                )
            return published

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
                "UPDATE jobs SET state='failed',options=options-'fixes',error_code=%s,finished_at=now(),lease_until=NULL WHERE id=%s AND state='running' AND lease_token=%s",
                (code, ident, lease),
            )

    def recover_expired(self):
        with self.pool.connection() as c:
            c.execute(
                "UPDATE jobs SET state='failed',options=options-'fixes',error_code='worker_timeout',finished_at=now() WHERE state='running' AND lease_until<now()"
            )
            c.execute(
                "UPDATE jobs SET state='failed',options=options-'fixes',error_code='upload_interrupted',finished_at=now() WHERE state='uploading' AND created_at<now()-interval '15 minutes'"
            )
            c.execute("DELETE FROM sessions WHERE expires_at<now()")

    def begin_delete(self, workspace, ident):
        with self.pool.connection() as c:
            return c.execute(
                "UPDATE jobs SET state='deleting' WHERE workspace_id=%s AND id=%s AND state IN ('queued','completed','failed','cancelled','deleting') RETURNING *",
                (workspace, ident),
            ).fetchone()

    def expired_guest_jobs(self):
        with self.pool.connection() as c:
            c.execute("SELECT pg_advisory_xact_lock(711382931)")
            return c.execute("""WITH expired AS (
                SELECT j.id FROM jobs j JOIN workspaces w ON w.id=j.workspace_id
                WHERE w.kind='guest' AND w.expires_at<=now()
                AND j.state NOT IN ('uploading','running')
                ORDER BY j.created_at LIMIT 100 FOR UPDATE OF j
            ) UPDATE jobs SET state='deleting' FROM expired WHERE jobs.id=expired.id RETURNING jobs.*""").fetchall()

    def prune_guests(self):
        with self.pool.connection() as c:
            c.execute(
                "DELETE FROM workspaces w WHERE kind='guest' AND expires_at<=now() AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.workspace_id=w.id)"
            )

    def finish_delete(self, ident):
        with self.pool.connection() as c:
            c.execute("DELETE FROM jobs WHERE id=%s AND state='deleting'", (ident,))
