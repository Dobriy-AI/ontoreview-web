"""Private, versioned decisions over one immutable assessment."""

import hmac
import json
from hashlib import sha256
from typing import Literal

from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import Field, ValidationError

from .database import engine_revision
from .options import Attribution, Decision, FieldValue, JobOptions, Options

CONFLICT = "This review changed in another tab or device. Your edits have not been overwritten."
STALE = "The source or suggestions changed. Run current checks before reviewing fixes."


class KeptDraft(Options):
    model: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,100}$")
    field: Literal["definition", "description", "domain", "range"]
    value: FieldValue
    receipt: str = Field(pattern=r"^[0-9a-f]{64}$")


class Entry(Decision):
    attribution: None = None  # Only the server can attach provenance to a published fix.
    status: Literal["accepted", "editing", "ignored", "future"]
    draft: KeptDraft | None = None


class Changes(Options):
    version: int = Field(ge=0)
    entries: list[Entry] = Field(min_length=1, max_length=1000)
    last: str = Field(pattern=r"^[0-9a-f]{12}$")


def receipt(secret, job, reviewer, suggestion, draft):
    # A receipt lets the browser discard suggestions without the server storing them.
    data = [
        "ontoreview-draft-v1",
        str(job),
        reviewer,
        suggestion,
        draft["model"],
        draft["field"],
        draft["value"],
    ]
    return hmac.digest(
        secret.get_secret_value().encode(), json.dumps(data).encode(), "sha256"
    ).hex()


def validate(entry, item):
    if not item or item["fingerprint"] != entry.fingerprint:
        raise HTTPException(409, STALE)
    fields = {field["name"]: field for field in item["fields"]}
    if (
        entry.values.keys() - fields.keys()
        or entry.option >= max(1, len(item["options"]))
        or (entry.option and fields)
        or (entry.status == "accepted" and (item["kind"] == "M" or not (fields or item["options"])))
        or (entry.draft and entry.draft.field not in fields)
        or (item.get("rule") == "FX010" and not entry.draft)
    ):
        raise HTTPException(422, "Invalid decision for this suggestion.")
    for name, value in entry.values.items():
        field = fields[name]
        if (
            field["kind"] in {"choice", "license"}
            and field["choices"]
            and value
            and value not in dict(field["choices"])
        ):
            raise HTTPException(422, "Choose an available field value.")


class Review:
    def __init__(self, db, workspace, job, reviewer, document):
        self.db = db
        self.workspace = workspace
        self.job = job
        self.reviewer = reviewer
        web = document.get("web", {})
        items = web.get("suggestions", []) + web.get("refinements", [])
        if web.get("revision") or not items:
            raise HTTPException(404, "No editable suggestions for this assessment.")
        self.items = {s["id"]: s for s in items}
        self.source = document["source"]["sha256"]
        iri = document.get("ontology", {}).get("iri")
        # No global identity for anonymous ontologies. Only match the exact input.
        self.scope = sha256(
            json.dumps([iri or None, None if iri else self.source]).encode()
        ).hexdigest()

    def current(self, c, version=None):
        # Serialize with guest transfer and deletion. Check the binding after storage I/O.
        row = c.execute(
            """SELECT j.source_sha256,j.engine_revision FROM workspaces w
               JOIN jobs j ON j.workspace_id=w.id WHERE w.id=%s AND j.id=%s
               AND j.state='completed' AND j.profile='rules'
               AND (w.expires_at IS NULL OR w.expires_at>now()) FOR SHARE OF w FOR UPDATE OF j""",
            (self.workspace, self.job),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Review unavailable.")
        saved = c.execute(
            "SELECT * FROM review_progress WHERE job_id=%s AND reviewer=%s FOR UPDATE",
            (self.job, self.reviewer),
        ).fetchone()
        if (
            row["source_sha256"] != self.source
            or row["engine_revision"] != engine_revision()
            or (
                saved
                and (
                    saved["source_sha256"] != self.source
                    or saved["engine_revision"] != row["engine_revision"]
                )
            )
        ):
            raise HTTPException(409, STALE)
        saved = saved or {"entries": {}, "version": 0, "last_edited": None, "finished": False}
        if version is not None and version != saved["version"]:
            raise HTTPException(409, CONFLICT)
        for key, value in saved["entries"].items():
            validate(Entry.model_validate(value), self.items.get(key))
        return saved

    def read(self):
        with self.db.pool.connection() as c:
            saved = self.current(c)
            pending = c.execute(
                """SELECT suggestion_id, candidate FROM draft_candidates
                WHERE job_id=%s AND reviewer=%s AND candidate IS NOT NULL ORDER BY started_at""",
                (self.job, self.reviewer),
            ).fetchall()
            matches = c.execute(
                """SELECT fingerprint FROM review_ignores WHERE workspace_id=%s AND reviewer=%s
                   AND ontology=%s AND fingerprint=ANY(%s)""",
                (
                    self.workspace,
                    self.reviewer,
                    self.scope,
                    [s["fingerprint"] for s in self.items.values()],
                ),
            ).fetchall()
        ignored = {x["fingerprint"] for x in matches}
        return {
            "pending": {row["suggestion_id"]: row["candidate"] for row in pending},
            "version": saved["version"],
            "entries": saved["entries"],
            "last": saved["last_edited"],
            "finished": saved["finished"],
            "future": [key for key, s in self.items.items() if s["fingerprint"] in ignored],
        }

    def save(self, changes, secret):
        ids = {e.id for e in changes.entries}
        if len(ids) != len(changes.entries) or changes.last not in ids:
            raise HTTPException(422, "Send each changed suggestion once.")
        with self.db.pool.connection() as c:
            entries = self.current(c, changes.version)["entries"]
            for entry in changes.entries:
                validate(entry, self.items.get(entry.id))
                old = entries.get(entry.id, {})
                if entry.draft:
                    draft = entry.draft.model_dump()
                    if draft != old.get("draft") and not hmac.compare_digest(
                        entry.draft.receipt,
                        receipt(secret, self.job, self.reviewer, entry.id, draft),
                    ):
                        raise HTTPException(422, "This AI draft could not be verified.")
                    if draft != old.get("draft"):
                        c.execute(
                            """DELETE FROM draft_candidates WHERE job_id=%s AND reviewer=%s
                               AND suggestion_id=%s AND candidate->>'receipt'=%s""",
                            (self.job, self.reviewer, entry.id, entry.draft.receipt),
                        )
                entries[entry.id] = entry.model_dump(exclude_none=True)
            # Apply bulk selections in at most two queries. A restore and a new
            # acceptance may be coalesced into a single save.
            scope = (self.workspace, self.reviewer, self.scope)
            remember = [e.fingerprint for e in changes.entries if e.status == "future"]
            restore = [e.fingerprint for e in changes.entries if e.status != "future"]
            if remember:
                c.execute(
                    """INSERT INTO review_ignores (workspace_id,reviewer,ontology,fingerprint)
                    SELECT %s,%s,%s,unnest(%s::text[]) ON CONFLICT DO NOTHING""",
                    (*scope, remember),
                )
            if restore:
                c.execute(
                    """DELETE FROM review_ignores WHERE workspace_id=%s AND reviewer=%s
                    AND ontology=%s AND fingerprint=ANY(%s)""",
                    (*scope, restore),
                )
            if len(json.dumps(entries, ensure_ascii=False).encode()) > 512 * 1024:
                raise HTTPException(
                    413, "Review exceeds the draft size limit. Shorten your edits and retry."
                )
            version = changes.version + 1
            c.execute(
                """INSERT INTO review_progress
                        (job_id,reviewer,version,source_sha256,engine_revision,entries,last_edited)
                        VALUES (%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (job_id,reviewer) DO UPDATE SET entries=excluded.entries,
                        last_edited=excluded.last_edited,version=excluded.version,updated_at=now(),
                        finished=false,submitted_job=NULL""",
                (
                    self.job,
                    self.reviewer,
                    version,
                    self.source,
                    engine_revision(),
                    Jsonb(entries),
                    changes.last,
                ),
            )
            return {"version": version}

    def options(self, version, build):
        with self.db.pool.connection() as c:
            entries = self.current(c, version)["entries"]
        fixes = []
        for key, item in self.items.items():
            if entries.get(key, {}).get("status") != "accepted":
                continue
            entry = Entry.model_validate(entries[key])
            if entry.values.keys() != {field["name"] for field in item["fields"]} or any(
                not value.strip() for value in entry.values.values()
            ):
                raise HTTPException(422, "Complete the selected fields first.")
            decision = Decision(**entry.model_dump(exclude={"status", "draft"}))
            if draft := entry.draft:
                decision.attribution = Attribution(
                    model=draft.model, edited=entry.values[draft.field] != draft.value
                )
            fixes.append(decision)
        if not fixes:
            raise HTTPException(422, "Accept at least one change first.")
        try:
            return JobOptions(build=build, fixes=fixes)
        except ValidationError:
            raise HTTPException(422, "Select fewer changes for this copy.") from None
