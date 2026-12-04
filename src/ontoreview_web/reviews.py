"""Authenticated review results and jobs created from saved ontology inputs."""

import io
import json
import sqlite3
from hashlib import sha256
from importlib.metadata import distribution
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

from .contracts import MAX_RESULT, SCHEMAS, bundle_inputs
from .database import QueueFull


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: Literal["rules", "compare", "interoperability"]
    source_job_id: UUID
    reference_job_id: UUID | None = None


def register_reviews(app, db, objects, settings, workspace_access, current_user, public_job):
    @app.get("/api/workspaces/{workspace_id}/jobs/{job_id}/result")
    def result(request: Request, workspace_id: UUID, job_id: UUID):
        workspace_access(request, workspace_id)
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
        rows = [db.job(workspace_id, ident) for ident in ids]
        if any(not row or row["profile"] != "rules" or row["state"] != "completed" for row in rows):
            raise HTTPException(404, "A completed ontology run was not found in this workspace")
        filename = rows[0]["original_name"] if body.profile == "rules" else body.profile + ".json"
        try:
            job = db.new_job(
                workspace_id,
                user["subject"],
                filename,
                settings.max_active_per_workspace,
                settings.max_queued_jobs,
                profile=body.profile,
                guest_active_limit=settings.max_guest_active_jobs,
                guest_job_limit=settings.max_guest_jobs,
            )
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
        path = distribution("ontoreview").locate_file("ontoreview/data/iri/top_terms.sqlite3")
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as connection:
            connection.row_factory = sqlite3.Row
            where = "WHERE t.iri LIKE ? ESCAPE '\\' OR t.labels LIKE ? ESCAPE '\\'"
            total = connection.execute(
                "SELECT count(*) FROM terms t " + where, (pattern, pattern)
            ).fetchone()[0]
            rows = connection.execute(
                "SELECT t.*,d.metadata FROM terms t JOIN documents d ON d.key=t.document_key "
                + where
                + " ORDER BY t.iri,t.document_key LIMIT 100 OFFSET ?",
                (pattern, pattern, offset),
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
