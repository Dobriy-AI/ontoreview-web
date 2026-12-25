"""Preview, explicitly authorise and save optional checks outside the assessment."""

import json
import subprocess
import sys
from hashlib import sha256
from urllib.parse import urldefrag, urlsplit
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from itsdangerous import BadData, URLSafeTimedSerializer
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .external_inputs import QUERY, SERVICES

DAILY_LIMIT = 20
SITE_LIMIT = 500


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service: str = Field(max_length=16)
    target: int = Field(ge=0, lt=50)


class Approval(Selection):
    ticket: str = Field(max_length=1024)
    consent: bool


def choices(document):
    web = document.get("web", {})
    inputs = web.get("external_inputs", {})
    robot = document.get("evaluations", {}).get("robot", {}).get("status") == "ran"
    result = {service: [] for service in SERVICES}
    if xml := inputs.get("xml"):
        result["oops"].append(
            {
                "kind": "oops",
                "provider": "OOPS! at oops.linkeddata.es",
                "label": "Root ontology as RDF/XML",
                "scope": "Upload the full root graph, including annotations and import links. Excludes separate project files. "
                + (
                    "Skips P08, P32 and P41 already covered by ROBOT."
                    if robot
                    else "Checks the full pitfall catalogue."
                ),
                "xml": xml,
                "robot": robot,
            }
        )
    if iri := inputs.get("iri"):
        result["iri"].append(
            {
                "kind": "iri",
                "provider": urlsplit(iri).hostname,
                "label": iri,
                "scope": "Request the ontology IRI over HTTPS and compare the returned ontology headers. No ontology upload.",
                "url": iri,
            }
        )
    for iri, roles in inputs.get("ols", []):
        result["ols"].append(
            {
                "kind": "ols",
                "provider": "EMBL-EBI OLS at www.ebi.ac.uk",
                "label": iri,
                "scope": "Look up this exact IRI as "
                + ", ".join(role.replace("_", " ") for role in roles)
                + ". No ontology upload.",
                "url": iri,
                "roles": roles,
            }
        )
    for kind, url in inputs.get("endpoints", []):
        sparql = kind == "sparql"
        result["endpoints"].append(
            {
                "kind": kind,
                "provider": urlsplit(url).hostname,
                "label": ("SPARQL " if sparql else "RDF dump ") + url,
                "scope": (
                    "Send this read-only SPARQL query via GET. " + QUERY
                    if sparql
                    else "Send a HEAD request for the RDF dump. No download."
                ),
                "url": url,
            }
        )
    return result


def describe(document, enabled):
    inputs = document.get("web", {}).get("external_inputs")
    reasons = {
        "oops": "The root graph could not be represented as RDF/XML within 1 MiB.",
        "iri": "Requires one named HTTPS ontology IRI without credentials or a query string.",
        "ols": "No eligible external class or property IRIs.",
        "endpoints": "No eligible HTTPS SPARQL or RDF dump addresses.",
    }
    groups = []
    for service, targets in choices(document).items():
        notes = []
        if service not in enabled:
            notes.append("This service is paused.")
        elif inputs is None:
            notes.append(
                "No preview data in this report. Run current checks or try a smaller input."
            )
        elif not targets:
            notes.append(reasons[service])
        if count := (inputs or {}).get(service + "_skipped"):
            notes.append(f"{count} additional addresses skipped by format or size limits.")
        if service == "ols":
            notes.append("BioPortal skipped. No service key configured.")
        groups.append(
            {
                "service": service,
                "notes": notes,
                "targets": [t["label"] for t in targets] if service in enabled else [],
            }
        )
    return groups


def failed(message):
    return {"state": "failed", "message": message, "rows": []}


def execute(target):
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "ontoreview_web.external_runner"],
            env={
                "DO_NOT_TRACK": "1",
                "ONTOREVIEW_TELEMETRY": "off",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            input=json.dumps(target).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=24,
            check=True,
        )
        return json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        return failed("The provider timed out.")
    except (OSError, ValueError, subprocess.CalledProcessError):
        return failed("This check could not finish within service limits.")


def reserve(db, job_id, account, body, nonce):
    # All replicas share a short quota transaction. Never hold it during a call.
    with db.pool.connection() as c:
        c.execute("SELECT pg_advisory_xact_lock(711382933)")
        if not c.execute(
            "SELECT 1 FROM external_services WHERE service=%s AND enabled FOR SHARE",
            (body.service,),
        ).fetchone():
            raise HTTPException(409, "This service is paused.")
        c.execute("DELETE FROM external_usage WHERE started_at < now() - interval '1 day'")
        counts = c.execute(
            """SELECT count(*) FILTER(WHERE today) AS total,
            count(*) FILTER(WHERE today AND account=%s) AS personal,
            count(*) FILTER(WHERE running) AS active,
            count(*) FILTER(WHERE running AND account=%s) AS mine
            FROM (SELECT account, started_at >= date_trunc('day',now(),'UTC') AS today,
                NOT finished AND started_at > now()-interval '45 seconds' AS running FROM external_usage) u""",
            (account, account),
        ).fetchone()
        if counts["personal"] >= DAILY_LIMIT or counts["total"] >= SITE_LIMIT:
            raise HTTPException(
                429, "Daily external check limit reached. Try again after midnight UTC."
            )
        if counts["mine"] or counts["active"] >= 2:
            raise HTTPException(429, "A check is already running. Try again shortly.")
        row = c.execute(
            "INSERT INTO external_usage(ticket,account) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING ticket",
            (nonce, account),
        ).fetchone()
        if not row:
            raise HTTPException(409, "Already submitted. Preview again for another check.")
        c.execute(
            """INSERT INTO external_results(ticket,job_id,reviewer,service,target)
            VALUES(%s,%s,%s,%s,%s)""",
            (nonce, job_id, account, body.service, body.target),
        )


def register(app, db, settings, workspace_access, load_result):
    path = "/api/workspaces/{workspace_id}/jobs/{job_id}/external"
    signer = URLSafeTimedSerializer(
        settings.session_secret.get_secret_value(), salt="external-preview-v1"
    )

    def read(request, workspace_id, job_id):
        user, _ = workspace_access(request, workspace_id)
        if user["is_guest"]:
            raise HTTPException(403, "Sign in to use external checks.")
        account = sha256((user["issuer"] + "\0" + user["subject"]).encode()).hexdigest()
        return account, load_result(workspace_id, job_id)

    @app.get(path)
    def history(request: Request, workspace_id: UUID, job_id: UUID):
        account, document = read(request, workspace_id, job_id)
        with db.pool.connection() as c:
            enabled = {
                r["service"]
                for r in c.execute("SELECT service FROM external_services WHERE enabled")
            }
            recent = c.execute(
                """SELECT service,target,consented_at,outcome,
                consented_at < now()-interval '45 seconds' AS stale FROM external_results
                WHERE job_id=%s AND reviewer=%s ORDER BY consented_at DESC LIMIT 20""",
                (job_id, account),
            ).fetchall()
        targets = choices(document)
        for row in recent:
            if row.pop("stale") and not row["outcome"]:
                row["outcome"] = failed("The check was interrupted.")
            target = targets[row["service"]][row["target"]]
            row.update({key: target[key] for key in ("label", "provider", "scope")})
        return {"services": describe(document, enabled), "recent": recent, "limit": DAILY_LIMIT}

    def selection(request, workspace_id, job_id, body):
        account, document = read(request, workspace_id, job_id)
        options = choices(document).get(body.service, [])
        if body.target >= len(options):
            raise HTTPException(422, "Choose an available check.")
        target = options[body.target]
        digest = sha256(json.dumps(target, sort_keys=True).encode()).hexdigest()
        binding = [account, str(workspace_id), str(job_id), body.service, body.target, digest]
        return account, target, binding

    @app.post(path + "/preview")
    def preview(request: Request, workspace_id: UUID, job_id: UUID, body: Selection):
        _, target, binding = selection(request, workspace_id, job_id, body)
        with db.pool.connection() as c:
            if not c.execute(
                "SELECT 1 FROM external_services WHERE service=%s AND enabled", (body.service,)
            ).fetchone():
                raise HTTPException(409, "This service is paused.")
        content = target.get("xml") or (
            target["url"] if body.service == "ols" else urldefrag(target["url"]).url
        )
        return {
            "provider": target["provider"],
            "scope": target["scope"],
            "content": content,
            "ticket": signer.dumps([binding, str(uuid4())]),
        }

    @app.post(path + "/run")
    def run(request: Request, workspace_id: UUID, job_id: UUID, body: Approval):
        if not body.consent:
            raise HTTPException(422, "Confirm this transfer first.")
        account, target, binding = selection(request, workspace_id, job_id, body)
        try:
            signed, nonce = signer.loads(body.ticket, max_age=900)
        except BadData:
            raise HTTPException(409, "Preview the transfer again.") from None
        if signed != binding:
            raise HTTPException(409, "Preview this selection first.")
        reserve(db, job_id, account, body, nonce)
        outcome = execute(target)
        with db.pool.connection() as c:
            c.execute("UPDATE external_usage SET finished=true WHERE ticket=%s", (nonce,))
            c.execute(
                "UPDATE external_results SET outcome=%s WHERE ticket=%s", (Jsonb(outcome), nonce)
            )
        return outcome
