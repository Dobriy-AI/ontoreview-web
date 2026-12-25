"""One confirmed, separately metered request per step. Nothing runs in the background."""

import json
from hashlib import sha256
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from itsdangerous import BadData, URLSafeTimedSerializer
from psycopg.types.json import Jsonb
from pydantic import Field

from . import drafts, progress
from .database import QueueFull
from .options import Options

BASE = "/api/workspaces/{workspace_id}/jobs/{job_id}/draft-batch"


class Selection(Options):
    ids: list[Annotated[str, Field(pattern=r"^[a-f0-9]{12}$")]] = Field(min_length=1, max_length=5)


class Approval(Options):
    ticket: str = Field(max_length=2048)
    consent: bool


class Discard(Options):
    id: str = Field(pattern=r"^[a-f0-9]{12}$")
    receipt: str = Field(pattern=r"^[a-f0-9]{64}$")


def register(app, db, settings, workspace_access, load_result):
    tickets = URLSafeTimedSerializer(
        settings.session_secret.get_secret_value(), salt="draft-batch-v1"
    )

    def selection(request, workspace_id, job_id, ids):
        user, _ = workspace_access(request, workspace_id)
        if user["is_guest"]:
            raise HTTPException(403, "Sign in to request AI drafts.")
        if not settings.openai_api_key:
            raise HTTPException(503, "AI drafts are unavailable.")
        doc = load_result(workspace_id, job_id)
        review = progress.Review(db, workspace_id, job_id, user["subject"], doc)
        plans = [drafts.prepare(doc, key) for key in ids]
        # Bind every paid step to the exact preview, including its model and prompt.
        binding = [
            str(job_id),
            user["issuer"],
            user["subject"],
            review.source,
            [
                (key, review.items[key]["fingerprint"], plan.payload())
                for key, plan in zip(ids, plans, strict=True)
            ],
        ]
        digest = sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
        return user, review, plans, digest

    @app.post(BASE + "/preview")
    def preview(request: Request, workspace_id: UUID, job_id: UUID, body: Selection):
        ids = body.ids
        if len(set(ids)) != len(ids):
            raise HTTPException(422, "Select each field only once.")
        user, review, plans, digest = selection(request, workspace_id, job_id, ids)
        with db.pool.connection() as c:
            review.current(c)
        remaining = db.draft_allowance(user, settings)
        return {
            "items": [
                {"id": key, "field": plan.field, "context": plan.context}
                for key, plan in zip(ids, plans, strict=True)
            ],
            "model": drafts.MODEL,
            "remaining": remaining,
            "shortfall": max(0, len(ids) - remaining),
            "ticket": tickets.dumps([ids, digest, 0]) if remaining >= len(ids) else None,
        }

    @app.post(BASE + "/next")
    def step(request: Request, workspace_id: UUID, job_id: UUID, body: Approval):
        if not body.consent:
            raise HTTPException(422, "Confirm sending the selected contexts to OpenAI first.")
        try:
            ids, expected, index = tickets.loads(body.ticket, max_age=900)
        except BadData:
            raise HTTPException(422, "Preview the selected requests again.") from None
        user, review, plans, digest = selection(request, workspace_id, job_id, ids)
        if digest != expected:
            raise HTTPException(409, "The preview changed. Review the selected fields again.")
        key, lease = ids[index], uuid4()
        with db.pool.connection() as c:
            review.current(c)
            if not c.execute(
                """INSERT INTO draft_candidates(job_id,reviewer,suggestion_id,lease)
                   VALUES (%s,%s,%s,%s) ON CONFLICT (job_id,reviewer,suggestion_id)
                   DO UPDATE SET lease=excluded.lease,started_at=now()
                   WHERE draft_candidates.candidate IS NULL
                   AND draft_candidates.started_at < now() - interval '5 minutes'""",
                (job_id, review.reviewer, key, lease),
            ).rowcount:
                raise HTTPException(
                    409, "This field is drafting or ready in another tab. Reopen this review."
                )
            try:
                remaining = db.draft_allowance(
                    user, settings, reserve=True, needed=len(ids) - index, connection=c
                )
            except QueueFull:
                raise HTTPException(
                    429, "Too few requests remain. Preview a smaller selection."
                ) from None

        try:
            result = drafts.generate(plans[index], settings.openai_api_key)
        except HTTPException as error:
            if error.status_code != 502:
                raise
            with db.pool.connection() as c:
                c.execute(
                    "DELETE FROM draft_candidates WHERE job_id=%s AND lease=%s", (job_id, lease)
                )
            outcome = {"error": error.detail}
        else:
            draft = dict(result, model=drafts.MODEL)
            draft["receipt"] = progress.receipt(
                settings.session_secret, job_id, review.reviewer, key, draft
            )
            with db.pool.connection() as c:
                if not c.execute(
                    "UPDATE draft_candidates SET candidate=%s WHERE job_id=%s AND lease=%s",
                    (Jsonb(draft), job_id, lease),
                ).rowcount:
                    raise HTTPException(409, "This draft is no longer available.")
            outcome = {"draft": draft}
        return {
            **outcome,
            "id": key,
            "remaining": remaining,
            "ticket": tickets.dumps([ids, digest, index + 1]) if index + 1 < len(ids) else None,
        }

    @app.post(BASE + "/discard")
    def discard(request: Request, workspace_id: UUID, job_id: UUID, body: Discard):
        user, _ = workspace_access(request, workspace_id)
        with db.pool.connection() as c:
            if not c.execute(
                """DELETE FROM draft_candidates d USING jobs j WHERE d.job_id=j.id AND
                   j.workspace_id=%s AND j.id=%s AND reviewer=%s AND suggestion_id=%s
                   AND candidate->>'receipt'=%s""",
                (workspace_id, job_id, user["subject"], body.id, body.receipt),
            ).rowcount:
                raise HTTPException(409, "Draft already reviewed. Reload the review.")
        return {"discarded": True}
