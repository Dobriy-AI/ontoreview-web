"""Authenticated review results and jobs created from saved ontology inputs."""

import base64
import io
import json
import re
import sqlite3
from contextlib import closing
from functools import cache
from hashlib import sha256
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import batches, drafts, external, progress
from .contracts import MAX_INPUT, MAX_REFERENCES, MAX_RESULT, SCHEMAS, bundle_inputs
from .database import QueueFull, ReviewConflict, engine_revision
from .options import Alignment, JobOptions


@cache
def _terms_uri():
    # The engine resolves the compressed package to its read-only snapshot.
    # Resolve once per process to avoid hashing the archive on each keystroke.
    from ontoreview.quality_checks.iri import bundled_db

    return bundled_db().resolve().as_uri() + "?mode=ro&immutable=1"


class DraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    consent: bool


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: Literal["rules", "compare", "interoperability"]
    source_job_id: UUID
    review_version: int | None = Field(default=None, ge=1, strict=True)
    reference_job_id: UUID | None = None
    additional_reference_job_ids: list[UUID] = Field(
        default_factory=list, max_length=MAX_REFERENCES - 1
    )
    options: JobOptions | None = None
    alignment: Alignment | None = None


class PublicationReceipt(BaseModel):
    # Store only private link metadata. Never accept access tokens or user-supplied URLs.
    model_config = ConfigDict(extra="forbid")
    repository: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9._-]{1,100}$")
    branch: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}$")
    revision: str = Field(pattern=r"^[a-f0-9]{40}$")
    status: Literal["pushed", "building", "live", "failed"]

    @model_validator(mode="after")
    def valid_target(self):
        if (
            self.repository.split("/")[1] in (".", "..")
            or ".." in self.branch
            or self.branch.endswith((".", ".lock"))
        ):
            raise ValueError("Invalid publication destination")
        return self


def register_reviews(app, db, objects, settings, workspace_access, current_user, public_job):
    def read_result(request: Request, workspace_id: UUID, job_id: UUID):
        workspace_access(request, workspace_id)
        return load_result(workspace_id, job_id)

    def load_result(workspace_id, job_id):
        row = db.job(workspace_id, job_id)
        if not row or row["state"] != "completed" or not row["result_key"]:
            raise HTTPException(404, "Completed result not found")
        if objects is None:
            raise HTTPException(503, "File storage is not configured")
        try:
            document = json.loads(objects.read(row["result_key"], MAX_RESULT))
            if document.get("schema") != SCHEMAS[row["profile"]]:
                raise ValueError("Unsupported result schema")
            return document
        except Exception:
            raise HTTPException(503, "The result could not be loaded. Please retry.") from None

    pages_path = "/api/workspaces/{workspace_id}/jobs/{job_id}/publications"

    def website(request, workspace_id, job_id):
        user, _ = workspace_access(request, workspace_id)
        document = load_result(workspace_id, job_id)
        for index, file in enumerate(document.get("web", {}).get("artifacts", [])):
            if file["name"] == "site.zip" and file.get("data"):
                return user["subject"], index
        raise HTTPException(409, "Build a website successfully before publishing this run.")

    @app.get(pages_path)
    def publications(request: Request, workspace_id: UUID, job_id: UUID):
        publisher, index = website(request, workspace_id, job_id)
        return {"artifact": index, "history": db.publications(workspace_id, job_id, publisher)}

    @app.put(pages_path)
    def record_publication(
        request: Request, workspace_id: UUID, job_id: UUID, receipt: PublicationReceipt
    ):
        publisher, _ = website(request, workspace_id, job_id)
        try:
            return {"history": db.publications(workspace_id, job_id, publisher, receipt)}
        except ReviewConflict:
            raise HTTPException(409, "The website is no longer available.") from None

    def draft_for(request, workspace_id, job_id, suggestion_id):
        user, _ = workspace_access(request, workspace_id)
        if user["is_guest"]:
            raise HTTPException(403, "Sign in to request an AI draft.")
        if not settings.openai_api_key:
            raise HTTPException(503, "AI drafts are unavailable.")
        return user, drafts.prepare(load_result(workspace_id, job_id), suggestion_id)

    draft_path = "/api/workspaces/{workspace_id}/jobs/{job_id}/drafts/{suggestion_id}"

    @app.get(draft_path)
    def draft_preview(request: Request, workspace_id: UUID, job_id: UUID, suggestion_id: str):
        user, draft = draft_for(request, workspace_id, job_id, suggestion_id)
        return {
            "field": draft.field,
            "context": draft.context,
            "model": drafts.MODEL,
            "remaining": db.draft_allowance(user, settings),
        }

    @app.post(draft_path)
    def request_draft(
        request: Request, workspace_id: UUID, job_id: UUID, suggestion_id: str, body: DraftRequest
    ):
        if not body.consent:
            raise HTTPException(422, "Confirm sending this context to OpenAI first.")
        user, draft = draft_for(request, workspace_id, job_id, suggestion_id)
        try:
            remaining = db.draft_allowance(user, settings, reserve=True)
        except QueueFull:
            raise HTTPException(
                429, "Daily draft limit reached. Try again after midnight UTC."
            ) from None
        generated = {**drafts.generate(draft, settings.openai_api_key), "model": drafts.MODEL}
        return {
            **generated,
            "remaining": remaining,
            "receipt": progress.receipt(
                settings.session_secret, job_id, user["subject"], suggestion_id, generated
            ),
        }

    def review(workspace_id, job_id, user):
        return progress.Review(
            db, workspace_id, job_id, user["subject"], load_result(workspace_id, job_id)
        )

    external.register(app, db, settings, workspace_access, load_result)
    batches.register(app, db, settings, workspace_access, load_result)

    review_path = "/api/workspaces/{workspace_id}/jobs/{job_id}/review"

    @app.get(review_path)
    def get_review(request: Request, workspace_id: UUID, job_id: UUID):
        user, _ = workspace_access(request, workspace_id)
        return review(workspace_id, job_id, user).read()

    @app.put(review_path)
    def save_review(request: Request, workspace_id: UUID, job_id: UUID, body: progress.Changes):
        user, _ = workspace_access(request, workspace_id)
        return review(workspace_id, job_id, user).save(body, settings.session_secret)

    @app.get("/api/workspaces/{workspace_id}/jobs/{job_id}/result")
    def result(request: Request, workspace_id: UUID, job_id: UUID):
        document = read_result(request, workspace_id, job_id)
        document.get("web", {}).pop("external_inputs", None)
        for item in document.get("web", {}).get("artifacts", []):
            item.pop("data", None)
        return document

    @app.get("/api/workspaces/{workspace_id}/jobs/{job_id}/artifacts/{index}")
    def artifact(request: Request, workspace_id: UUID, job_id: UUID, index: int):
        document = read_result(request, workspace_id, job_id)
        artifacts = document.get("web", {}).get("artifacts", [])
        if not 0 <= index < len(artifacts) or not re.fullmatch(
            r"[a-zA-Z0-9][a-zA-Z0-9_.-]{1,79}", artifacts[index]["name"]
        ):
            raise HTTPException(404, "File not found")
        item = artifacts[index]
        return Response(
            base64.b64decode(item["data"], validate=True),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": 'attachment; filename="' + item["name"] + '"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/workspaces/{workspace_id}/analyses", status_code=201)
    def analyse(request: Request, workspace_id: UUID, body: AnalysisRequest):
        user, _ = workspace_access(request, workspace_id)
        if objects is None:
            raise HTTPException(503, "File storage is not configured")
        ids = [body.source_job_id]
        if body.profile != "rules":
            if body.reference_job_id is None:
                raise HTTPException(422, "Choose a reference ontology")
            if body.reference_job_id == body.source_job_id:
                raise HTTPException(422, "Choose two different ontology runs")
            ids.append(body.reference_job_id)
        if body.additional_reference_job_ids and body.profile != "interoperability":
            raise HTTPException(422, "Additional references require an interoperability run.")
        ids.extend(body.additional_reference_job_ids)
        if len(set(ids)) != len(ids):
            raise HTTPException(422, "Choose distinct source and reference runs.")
        if (
            body.alignment
            and body.alignment.reference_domains
            and len(body.alignment.reference_domains) != len(ids) - 1
        ):
            raise HTTPException(422, "Provide field selections for each reference.")
        rows = [db.job(workspace_id, ident) for ident in ids]
        if any(not row or row["profile"] != "rules" or row["state"] != "completed" for row in rows):
            raise HTTPException(404, "A completed ontology run was not found in this workspace")
        if sum(row["source_bytes"] for row in rows) > 2 * MAX_INPUT:
            raise HTTPException(413, "Source and references together must fit within 20 MiB.")
        if (
            body.profile == "interoperability"
            and len({r["source_sha256"] for r in rows[1:]}) != len(rows) - 1
        ):
            raise HTTPException(422, "Each reference must have different content.")
        if body.profile != "rules" and body.options is not None:
            raise HTTPException(422, "Build settings apply to a single input")
        options = body.options or JobOptions()
        if options.alignment != Alignment() or (
            body.alignment is not None and body.profile != "interoperability"
        ):
            raise HTTPException(422, "Alignment settings require an interoperability run")
        if body.alignment:
            options.alignment = body.alignment
        binding = None
        if body.review_version is not None:
            if body.options is not None or body.profile != "rules":
                raise HTTPException(422, "Saved reviews only apply to their original assessment.")
            options = review(workspace_id, body.source_job_id, user).options(
                body.review_version, rows[0]["options"].get("build", {})
            )
            binding = (body.source_job_id, body.review_version)
        elif options.fixes:
            if any(d.attribution for d in options.fixes):
                raise HTTPException(422, "AI attribution requires a verified saved review.")
            if rows[0]["engine_revision"] != engine_revision():
                raise HTTPException(409, "Run current checks before applying fixes")
            # Regenerate suggestions against identical settings on the authorized source.
            options = JobOptions(build=rows[0]["options"].get("build", {}), fixes=options.fixes)
        filename = rows[0]["original_name"] if body.profile == "rules" else body.profile + ".json"
        try:
            job = db.new_job(
                workspace_id,
                user["subject"],
                filename,
                settings.max_active_per_workspace,
                settings.max_queued_jobs,
                profile=body.profile,
                review=binding,
                options=options.model_dump(exclude_defaults=True),
                guest_active_limit=settings.max_guest_active_jobs,
                guest_job_limit=settings.max_guest_jobs,
            )
        except ReviewConflict:
            raise HTTPException(409, progress.CONFLICT) from None
        except QueueFull:
            raise HTTPException(
                429,
                "An assessment is already active or capacity is full. Try again shortly. In guest mode, delete older runs if your workspace is full.",
            ) from None
        try:
            inputs = [
                (row, objects.read(row["source_key"], settings.max_upload_bytes)) for row in rows
            ]
            for row, data in inputs:
                if sha256(data).hexdigest() != row["source_sha256"]:
                    raise ValueError("Stored input hash mismatch")
            data = inputs[0][1] if body.profile == "rules" else bundle_inputs(inputs)
            objects.put(job["source_key"], io.BytesIO(data))
            queued = db.enqueue(job["id"], len(data), sha256(data).hexdigest())
            if not queued:
                raise ValueError("Job no longer accepts completion")
            return public_job(queued)
        except Exception:
            try:
                objects.delete(job["source_key"])
            except Exception:
                pass  # Failed row retains the key for explicit deletion or retry.
            db.upload_failed(job["id"])
            raise HTTPException(503, "The analysis could not be prepared. Please retry.") from None

    @app.get("/api/terms")
    def terms(
        request: Request,
        q: str = Query("", max_length=200),
        offset: int = Query(0, ge=0, le=1000000),
    ):
        current_user(request)
        where = ""
        params = ()
        if q:
            pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where = "WHERE t.iri LIKE ? ESCAPE '\\' OR t.labels LIKE ? ESCAPE '\\'"
            params = (pattern, pattern)
        with closing(sqlite3.connect(_terms_uri(), uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            count = connection.execute("SELECT count(*) FROM terms t " + where, params)
            total = count.fetchone()[0]
            rows = connection.execute(
                "SELECT t.*,d.metadata FROM terms t JOIN documents d ON d.key=t.document_key "
                + where
                + " ORDER BY t.iri,t.document_key LIMIT 100 OFFSET ?",
                (*params, offset),
            ).fetchall()
            items = []
            for row in rows:
                items.append(
                    {
                        "iri": row["iri"],
                        "labels": json.loads(row["labels"]),
                        "types": json.loads(row["types"]),
                        "deprecated": bool(row["deprecated"]),
                        "ontology": json.loads(row["metadata"]).get("title") or row["document_key"],
                    }
                )
        return {"terms": items, "total": total, "offset": offset, "limit": 100}
