"""HTTP boundary. Parsing is deliberately absent from the web process."""

import logging
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from joserfc.errors import JoseError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.sessions import SessionMiddleware

from .contracts import FORMATS
from .database import Database, QueueFull, engine_revision
from .identity import IdentityUnavailable, KeycloakOrganisations
from .options import BuildOptions, rule_catalog
from .presentation import brand_asset, navigation_icon, upstream_presentation
from .projects import ProjectError, store_project
from .reviews import register_reviews
from .settings import Settings
from .storage import ObjectStorage

log = logging.getLogger(__name__)
COOKIE = "ontoweb_session"


def public_job(row):
    fields = (
        "id",
        "workspace_id",
        "state",
        "original_name",
        "source_sha256",
        "source_bytes",
        "engine_revision",
        "profile",
        "summary",
        "error_code",
        "created_at",
        "started_at",
        "finished_at",
    )
    return {key: row[key] for key in fields} | {
        "publication": row.get("publication"),
        "review_in_progress": row.get("review_in_progress", False),
        "output": row.get("options", {}).get("build", {}).get("output", "check")
        if row["profile"] == "rules"
        else row["profile"],
    }


def create_app(settings=None, *, database=None, storage=None, organisations=None):
    settings = settings or Settings()
    db = database or Database(settings.database_url.get_secret_value())
    objects = storage or (ObjectStorage(settings) if settings.s3_endpoint else None)
    identity = organisations or KeycloakOrganisations(settings)

    @asynccontextmanager
    async def lifespan(app):
        db.open()
        settings.scratch_dir.mkdir(parents=True, exist_ok=True)
        yield
        identity.close()
        db.close()

    app = FastAPI(title="OntoReview Web", lifespan=lifespan)
    app.state.database = db
    app.state.storage = objects
    app.state.organisations = identity
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret.get_secret_value(),
        session_cookie="ontoweb_oauth",
        max_age=600,
        same_site="lax",
        https_only=settings.secure_cookies,
    )
    oauth = OAuth()
    if settings.login_configured:
        oauth.register(
            "keycloak",
            client_id=settings.oidc_client_id,
            client_secret=settings.oidc_client_secret.get_secret_value(),
            server_metadata_url=settings.issuer + "/.well-known/openid-configuration",
            client_kwargs={"scope": "openid profile email", "code_challenge_method": "S256"},
        )
    app.state.oauth = oauth
    origins = {urlsplit(value).netloc: value for value in settings.public_origins}

    @app.middleware("http")
    async def origin_boundary(request, call_next):
        host = request.headers.get("host", "").lower()
        origin = origins.get(host)
        if origin is None:
            return JSONResponse({"detail": "Unknown service host"}, status_code=400)
        request.state.origin = origin
        # Both domains are allowed, but cross-origin writes are not. No broad CORS policy.
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and request.headers.get("origin") != origin
        ):
            return JSONResponse(
                {"detail": "Request origin does not match this session"}, status_code=403
            )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Native guest forms need their same-origin Origin header, including without JS.
        response.headers["Referrer-Policy"] = (
            "same-origin" if request.url.path in {"/auth", "/auth/"} else "no-referrer"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' https://featurehub.dobriy.ai/widget.js; "
            "style-src 'self' 'unsafe-inline'; font-src 'self'; "
            "connect-src 'self' https://featurehub.dobriy.ai https://matomo.dobriy.ai; "
            "img-src 'self' data: blob: https://matomo.dobriy.ai; "
            "frame-src 'self' https://featurehub.dobriy.ai https://www.youtube-nocookie.com; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        # The token-entry document never runs analytics, feedback or other third-party code.
        if request.url.path in {"/publish", "/assets/publish.html"}:
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
                "img-src 'self'; connect-src 'self' https://api.github.com; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            )
            response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        return response

    def current_user(request):
        user = db.session(request.cookies.get(COOKIE), request.state.origin)
        if not user:
            raise HTTPException(401, "Sign in to continue")
        return user

    def workspace_access(request, ident):
        user = current_user(request)
        workspace = db.get_workspace(ident)
        if not workspace or workspace["issuer"] != user["issuer"]:
            raise HTTPException(404, "Workspace not found")
        if workspace["kind"] in {"personal", "guest"}:
            allowed = workspace["subject"] == user["subject"]
            if workspace["kind"] == "guest":
                allowed = (
                    allowed and user["is_guest"] and db.guest_workspace(user["subject"]) is not None
                )
        else:
            allowed = not user["is_guest"] and any(
                item["id"] == workspace["organisation_id"]
                for item in identity.for_user(user["subject"])
            )
        if not allowed:
            raise HTTPException(404, "Workspace not found")
        return user, workspace

    @app.exception_handler(IdentityUnavailable)
    async def identity_error(request, error):
        return JSONResponse(
            {"detail": "Organisation access is temporarily unavailable"}, status_code=503
        )

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        try:
            with db.pool.connection() as c:
                c.execute("SELECT 1 FROM schema_migrations LIMIT 1")
        except Exception:
            raise HTTPException(503, "Database is not ready") from None
        return {"status": "ok"}

    @app.get("/auth/login")
    @app.get("/auth/register")
    async def login(request: Request):
        if not settings.login_configured:
            raise HTTPException(503, "Account connection is not configured yet")
        return await oauth.keycloak.authorize_redirect(
            request,
            request.state.origin + "/auth/callback",
            **({"prompt": "create"} if request.url.path == "/auth/register" else {}),
        )

    def session_response(value, seconds):
        response = RedirectResponse("/app", status_code=303)
        response.set_cookie(
            COOKIE,
            value,
            httponly=True,
            secure=settings.secure_cookies,
            samesite="lax",
            max_age=seconds,
            path="/",
        )
        return response

    @app.post("/auth/guest")
    def guest(request: Request):
        # Repeated clicks reuse this browser's session without extending its expiry.
        if db.session(request.cookies.get(COOKIE), request.state.origin):
            return RedirectResponse("/app", status_code=303)
        try:
            value = db.create_guest(
                request.state.origin, settings.guest_seconds, settings.max_guest_workspaces
            )
        except QueueFull:
            return RedirectResponse("/auth?reason=busy", status_code=303)
        return session_response(value, settings.guest_seconds)

    @app.get("/auth/callback")
    async def callback(request: Request):
        if not settings.login_configured:
            raise HTTPException(503, "Account connection is not configured yet")
        try:
            token = await oauth.keycloak.authorize_access_token(request)
            profile = token["userinfo"]
            if profile["iss"] != settings.issuer or not profile.get("sub"):
                raise ValueError("Unexpected issuer or subject")
            if profile.get("email_verified") is not True:
                raise HTTPException(403, "Verify your account email before uploading ontologies")
            old_token = request.cookies.get(COOKIE)
            value = await run_in_threadpool(
                db.create_session,
                profile["iss"],
                profile["sub"],
                str(profile.get("name") or profile.get("preferred_username") or "Account"),
                profile.get("email"),
                request.state.origin,
                settings.session_seconds,
                previous_token=old_token,
            )
        except (OAuthError, JoseError, httpx.HTTPError, KeyError, ValueError):
            raise HTTPException(401, "Sign-in could not be verified. Please start again.") from None
        request.session.clear()
        return session_response(value, settings.session_seconds)

    @app.post("/auth/logout")
    def logout(request: Request):
        user = db.session(request.cookies.get(COOKIE), request.state.origin)
        if user and user["is_guest"]:
            db.end_guest(user["subject"])
        db.delete_session(request.cookies.get(COOKIE, ""))
        request.session.clear()
        response = RedirectResponse("/", status_code=303)
        response.delete_cookie(
            COOKIE, path="/", secure=settings.secure_cookies, httponly=True, samesite="lax"
        )
        return response

    @app.get("/api/config")
    def config():
        from ontoreview.quality_checks.cdi.si import OECD_FOS

        from .contracts import MAX_REFERENCES

        return {
            "scientific_fields": OECD_FOS,
            "max_references": MAX_REFERENCES,
            "environment": settings.environment,
            "login_configured": settings.login_configured,
            "max_upload_bytes": settings.max_upload_bytes,
            "guest_seconds": settings.guest_seconds,
            "draft_daily_limit": settings.draft_daily_limit if settings.openai_api_key else 0,
            "engine_version": version("ontoreview"),
            "engine_revision": engine_revision(),
        }

    @app.get("/api/me")
    def me(request: Request):
        user = current_user(request)
        personal = (
            db.guest_workspace(user["subject"])
            if user["is_guest"]
            else db.workspace(user["issuer"], subject=user["subject"])
        )
        if personal is None:
            raise HTTPException(401, "Your guest session has ended")
        workspaces = [personal]
        if identity.configured and not user["is_guest"]:
            workspaces.extend(
                db.workspace(user["issuer"], organisation=item["id"], name=item["name"])
                for item in identity.for_user(user["subject"])
            )
        return {
            "user": {"name": user["name"], "email": user["email"], "is_guest": user["is_guest"]},
            "expires_at": user["expires_at"],
            "workspaces": workspaces,
            "organisations_configured": identity.configured and not user["is_guest"],
        }

    @app.get("/api/workspaces/{workspace_id}/jobs")
    def history(
        request: Request,
        workspace_id: UUID,
        limit: int = Query(50, ge=1, le=100),
        before: datetime | None = None,
    ):
        user, _ = workspace_access(request, workspace_id)
        return {
            "jobs": [
                public_job(row) for row in db.history(workspace_id, limit, before, user["subject"])
            ]
        }

    @app.get("/api/build-options")
    def build_options(request: Request):
        current_user(request)
        return {
            "rules": rule_catalog(),
            "defaults": BuildOptions().model_dump(),
            "formats": FORMATS,
            "outputs": {row[0]: row[1] for row in upstream_presentation()["FORMATS"]},
        }

    @app.post("/api/workspaces/{workspace_id}/jobs", status_code=201)
    async def upload(
        request: Request, workspace_id: UUID, filename: str = Query(min_length=1, max_length=200)
    ):
        user, _workspace = await run_in_threadpool(workspace_access, request, workspace_id)
        if objects is None:
            raise HTTPException(503, "File storage is not configured")
        if (
            Path(filename).name != filename
            or "\\" in filename
            or any(ord(c) < 32 for c in filename)
        ):
            raise HTTPException(400, "Choose a simple filename")
        project = request.headers.get("x-ontoreview-project") == "1"
        allowed = {".zip"} if project else FORMATS
        if Path(filename).suffix.lower() not in allowed:
            raise HTTPException(
                415, "Choose an RDF ontology, a LinkML YAML schema or a project ZIP"
            )
        try:
            options = BuildOptions.model_validate_json(
                request.headers.get("x-ontoreview-options", "{}")
            )
        except ValueError:
            raise HTTPException(
                422, "Invalid build settings. Check the language, appearance and rules."
            ) from None
        try:
            job = await run_in_threadpool(
                db.new_job,
                workspace_id,
                user["subject"],
                filename,
                settings.max_active_per_workspace,
                settings.max_queued_jobs,
                options={"build": options.model_dump(exclude_defaults=True)},
                guest_active_limit=settings.max_guest_active_jobs,
                guest_job_limit=settings.max_guest_jobs,
            )
        except QueueFull:
            raise HTTPException(
                429,
                "An assessment is already active or capacity is full. Try again shortly. In guest mode, delete older runs if your workspace is full.",
            ) from None
        size, digest = 0, sha256()
        try:
            # File stays on the configured scratch volume and is removed on every exit.
            with tempfile.TemporaryFile(dir=settings.scratch_dir) as file:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > settings.max_upload_bytes:
                        raise HTTPException(413, "Ontology exceeds the upload limit")
                    digest.update(chunk)
                    await run_in_threadpool(file.write, chunk)
                if size == 0:
                    raise HTTPException(400, "The uploaded file is empty")
                file.seek(0)
                checksum = digest.hexdigest()
                if project:
                    try:
                        size, checksum = await run_in_threadpool(
                            store_project, file, settings.max_upload_bytes
                        )
                    except ProjectError as exc:
                        raise HTTPException(422, str(exc)) from None
                await run_in_threadpool(objects.put, job["source_key"], file)
            row = await run_in_threadpool(db.enqueue, job["id"], size, checksum)
            if row is None:
                raise RuntimeError("Upload no longer accepts completion")
            return public_job(row)
        except Exception as error:
            # A timeout may follow a successful remote write. Always try cleanup.
            try:
                await run_in_threadpool(objects.delete, job["source_key"])
            except Exception:
                log.error("Upload cleanup pending for job %s", job["id"])
            await run_in_threadpool(db.upload_failed, job["id"])
            if isinstance(error, HTTPException):
                raise
            raise HTTPException(503, "Upload could not be stored. Please retry.") from None

    @app.get("/api/workspaces/{workspace_id}/jobs/{job_id}")
    def job(request: Request, workspace_id: UUID, job_id: UUID):
        workspace_access(request, workspace_id)
        row = db.job(workspace_id, job_id)
        if not row:
            raise HTTPException(404, "Assessment not found")
        return public_job(row)

    @app.get("/api/workspaces/{workspace_id}/jobs/{job_id}/download/{kind}")
    def download(request: Request, workspace_id: UUID, job_id: UUID, kind: str):
        workspace_access(request, workspace_id)
        row = db.job(workspace_id, job_id)
        key = row and {
            "input": row["source_key"],
            "result": row["result_key"] if row["state"] == "completed" else None,
        }.get(kind)
        if not key:
            raise HTTPException(404, "File not found")
        if objects is None:
            raise HTTPException(503, "File storage is not configured")
        return RedirectResponse(objects.download_url(key), status_code=303)

    @app.delete("/api/workspaces/{workspace_id}/jobs/{job_id}", status_code=204)
    def delete(request: Request, workspace_id: UUID, job_id: UUID):
        workspace_access(request, workspace_id)
        row = db.begin_delete(workspace_id, job_id)
        if not row:
            raise HTTPException(409, "Assessment is unavailable or still running")
        if objects is None:
            raise HTTPException(503, "File storage is not configured")
        try:
            for key in (row["source_key"], row["result_key"]):
                if key:
                    objects.delete(key)
            db.finish_delete(job_id)
        except Exception:
            raise HTTPException(
                503, "Deletion is pending. Retry to finish removing the files."
            ) from None

    register_reviews(app, db, objects, settings, workspace_access, current_user, public_job)

    assets = Path(__file__).with_name("static")
    app.mount("/assets", StaticFiles(directory=assets), name="assets")
    landing = Path(__file__).with_name("landing")
    app.mount("/landing", StaticFiles(directory=landing), name="landing")

    @app.get("/publish", include_in_schema=False)
    def publish(request: Request):
        if not db.session(request.cookies.get(COOKIE), request.state.origin):
            return RedirectResponse("/auth", status_code=303)
        return FileResponse(assets / "publish.html")

    @app.get("/presentation/ontoreview.css", include_in_schema=False)
    def upstream_css():
        return Response(upstream_presentation()["CSS"], media_type="text/css")

    @app.get("/presentation/logo.svg", include_in_schema=False)
    def upstream_logo():
        return Response(brand_asset("logo-dark.svg"), media_type="image/svg+xml")

    @app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
    def favicon():
        return FileResponse(landing / "assets/favicon-20261204.ico", media_type="image/x-icon")

    @app.api_route("/apple-touch-icon.png", methods=["GET", "HEAD"], include_in_schema=False)
    def touch_icon():
        return FileResponse(landing / "assets/apple-touch-icon-20261204.png")

    @app.api_route("/presentation/favicon.svg", methods=["GET", "HEAD"], include_in_schema=False)
    def upstream_favicon():
        return FileResponse(landing / "assets/favicon-20261204.svg", media_type="image/svg+xml")

    @app.get("/presentation/icons/{name}.svg", include_in_schema=False)
    def upstream_icon(name: str):
        icon = navigation_icon(name)
        if icon is None:
            raise HTTPException(404, "Icon not found")
        return Response(icon, media_type="image/svg+xml")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(landing / "index.html")

    @app.get("/imprint", include_in_schema=False)
    @app.get("/imprint/", include_in_schema=False)
    def imprint():
        return FileResponse(landing / "imprint.html")

    @app.get("/privacy", include_in_schema=False)
    @app.get("/privacy/", include_in_schema=False)
    def privacy():
        return FileResponse(landing / "privacy.html")

    @app.get("/about", include_in_schema=False)
    @app.get("/about/", include_in_schema=False)
    def about():
        return FileResponse(landing / "about.html")

    @app.get("/app", include_in_schema=False)
    @app.get("/app/", include_in_schema=False)
    def application(request: Request):
        if not db.session(request.cookies.get(COOKIE), request.state.origin):
            return RedirectResponse("/auth", status_code=303)
        return FileResponse(assets / "index.html")

    @app.get("/auth", include_in_schema=False)
    @app.get("/auth/", include_in_schema=False)
    def account_entry(request: Request):
        user = db.session(request.cookies.get(COOKIE), request.state.origin)
        if user and not user["is_guest"]:
            return RedirectResponse("/app", status_code=303)
        return FileResponse(assets / "access.html")

    return app
