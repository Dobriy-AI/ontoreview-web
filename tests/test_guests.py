"""Anonymous assessments remain private, bounded, temporary and upgradeable."""

from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from test_service import (
    ISSUER,
    NET,
    ORG,
    completed,
    personal,
    sign_in,
    upload,
)
from test_service import (
    service as service,
)

from ontoreview_web.app import COOKIE
from ontoreview_web.dispatcher import cleanup_guests

pytestmark = [
    pytest.mark.integration,
    pytest.mark.enable_socket,
    pytest.mark.allow_hosts(["127.0.0.1"]),
]


def guest(client):
    response = client.post("/auth/guest", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/app"
    return client.get("/api/me").json()["workspaces"][0]["id"]


def expire(db, workspace):
    with db.pool.connection() as c:
        c.execute("UPDATE sessions SET expires_at=now()-interval '1 second' WHERE is_guest=true")
        c.execute(
            "UPDATE workspaces SET expires_at=now()-interval '1 second' WHERE id=%s", (workspace,)
        )


def test_entry_routes_and_guest_cookie_reuse(service):
    client, db, _, memberships, _ = service
    for path in ["/app", "/app/"]:
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/auth"
    entry = client.get("/auth")
    assert "Continue without an account" in entry.text
    assert entry.headers["referrer-policy"] == "same-origin"
    response = client.post("/auth/guest", follow_redirects=False)
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
    assert "Max-Age=86400" in cookie and "Domain=" not in cookie
    token = client.cookies.get(COOKIE)
    me = client.get("/api/me").json()
    workspace = me["workspaces"][0]["id"]
    assert me["user"] == {"name": "Guest", "email": None, "is_guest": True}
    assert len(me["workspaces"]) == 1 and not me["organisations_configured"]
    assert me["expires_at"] == me["workspaces"][0]["expires_at"]
    memberships.for_user = lambda _: pytest.fail(
        "Guests must not query identity-provider membership"
    )
    assert guest(client) == workspace
    assert client.cookies.get(COOKIE) == token
    assert client.get("/api/me").json()["expires_at"] == me["expires_at"]
    assert 'id="ontology"' in client.get("/app").text
    with db.pool.connection() as c:
        assert (
            c.execute("SELECT token_hash FROM sessions").fetchone()["token_hash"]
            == sha256(token.encode()).hexdigest()
        )


def test_guest_origin_and_csrf_boundary(service):
    client, db, _, _, _ = service
    assert client.post("/auth/guest", headers={"Origin": NET}).status_code == 403
    assert client.get("/auth/guest").status_code == 405
    workspace = guest(client)
    token = client.cookies.get(COOKIE)
    client.cookies.set(COOKIE, token, domain="ontoreview.net")
    assert client.get(NET + "/api/me").status_code == 401
    assert db.session(token, NET) is None
    assert upload(client, workspace).status_code == 201


def test_guest_has_real_reviews_and_cannot_access_another_workspace(service):
    client, db, objects, _, _ = service
    sign_in(client, db)
    signed_workspace = personal(client)
    signed_job = completed(client, db, objects, signed_workspace)
    client.cookies.clear()
    workspace = guest(client)
    first = completed(client, db, objects, workspace)
    second = completed(client, db, objects, workspace)
    base = f"/api/workspaces/{workspace}"
    assert client.get(f"{base}/jobs/{first}/result").status_code == 200
    assert (
        client.get(f"{base}/jobs/{first}/download/result", follow_redirects=False).status_code
        == 303
    )
    assert client.get("/api/terms?q=Person").status_code == 200
    assert (
        client.post(
            base + "/analyses",
            json={"profile": "compare", "source_job_id": first, "reference_job_id": second},
        ).status_code
        == 201
    )
    assert (
        client.post(
            base + "/analyses", json={"profile": "rules", "source_job_id": signed_job}
        ).status_code
        == 404
    )
    for other in [signed_workspace, workspace]:
        if other == workspace:
            client.cookies.clear()
            assert guest(client) != workspace
        path = f"/api/workspaces/{other}/jobs"
        ident = signed_job if other == signed_workspace else first
        for suffix in ["", f"/{ident}", f"/{ident}/result", f"/{ident}/download/input"]:
            assert client.get(path + suffix, follow_redirects=False).status_code == 404
        assert client.delete(f"{path}/{ident}").status_code == 404
        assert upload(client, other).status_code == 404


def test_expiry_blocks_access_and_cleanup_retries_without_touching_accounts(service):
    client, db, objects, _, _ = service
    sign_in(client, db)
    saved = personal(client)
    saved_job = completed(client, db, objects, saved)
    saved_keys = set(objects.data)
    client.cookies.clear()
    workspace = guest(client)
    ident = completed(client, db, objects, workspace)
    upload(client, workspace)
    expire(db, workspace)
    assert client.get("/api/me").status_code == 401
    assert client.get(f"/api/workspaces/{workspace}/jobs/{ident}/result").status_code == 401
    assert client.get("/app", follow_redirects=False).headers["location"] == "/auth"
    assert db.claim() is None
    objects.fail_delete = True
    cleanup_guests(db, objects)
    assert db.get_workspace(workspace)
    objects.fail_delete = False
    cleanup_guests(db, objects)
    assert db.get_workspace(workspace) is None
    assert set(objects.data) == saved_keys
    assert db.job(saved, saved_job)


def test_running_guest_job_finishes_before_cleanup(service):
    client, db, objects, _, _ = service
    workspace = guest(client)
    upload(client, workspace)
    job = db.claim()
    expire(db, workspace)
    cleanup_guests(db, objects)
    assert db.job(workspace, job["id"])["state"] == "running"
    key = job["source_key"] + ".result"
    objects.data[key] = b"{}"
    assert db.complete(job["id"], job["lease_token"], key, {})
    cleanup_guests(db, objects)
    assert not objects.data and db.get_workspace(workspace) is None


def test_logout_ends_guest_and_signed_in_visitors_bypass_entry(service):
    client, db, objects, _, _ = service
    workspace = guest(client)
    completed(client, db, objects, workspace)
    token = client.cookies.get(COOKIE)
    assert client.post("/auth/logout", follow_redirects=False).status_code == 303
    assert db.session(token, ORG) is None
    cleanup_guests(db, objects)
    assert not objects.data and db.get_workspace(workspace) is None
    signed_token = sign_in(client, db)
    saved = personal(client)
    assert guest(client) == saved
    assert client.cookies.get(COOKIE) == signed_token
    assert client.get("/auth", follow_redirects=False).headers["location"] == "/app"


def test_guest_capacity_preserves_signed_in_capacity(service):
    client, db, _, _, settings = service
    settings.max_guest_active_jobs = 1
    settings.max_guest_workspaces = 2
    workspace = guest(client)
    assert upload(client, workspace).status_code == 201
    client.cookies.clear()
    second = guest(client)
    assert upload(client, second).status_code == 429
    client.cookies.clear()
    response = client.post("/auth/guest", follow_redirects=False)
    assert response.headers["location"] == "/auth?reason=busy"
    sign_in(client, db)
    assert upload(client, personal(client)).status_code == 201


def test_guest_job_limit_applies_to_uploads_and_reruns(service):
    client, db, objects, _, settings = service
    settings.max_guest_jobs = 1
    workspace = guest(client)
    first = completed(client, db, objects, workspace)
    assert upload(client, workspace).status_code == 429
    assert (
        client.post(
            f"/api/workspaces/{workspace}/analyses",
            json={"profile": "rules", "source_job_id": first},
        ).status_code
        == 429
    )
    assert client.delete(f"/api/workspaces/{workspace}/jobs/{first}").status_code == 204
    assert upload(client, workspace).status_code == 201


def test_upgrade_merges_existing_history_and_preserves_running_job(service):
    client, db, objects, _, _ = service
    sign_in(client, db)
    saved = personal(client)
    first = completed(client, db, objects, saved)
    client.cookies.clear()
    workspace = guest(client)
    second = completed(client, db, objects, workspace)
    upload(client, workspace)
    running = db.claim()
    token = db.create_session(
        ISSUER, "alice", "Alice", None, ORG, 3600, previous_token=client.cookies.get(COOKIE)
    )
    client.cookies.clear()
    client.cookies.set(COOKIE, token)
    assert personal(client) == saved
    assert {str(row["id"]) for row in db.history(saved)} == {first, second, str(running["id"])}
    assert db.complete(running["id"], running["lease_token"], "result.json", {})
    assert upload(client, saved).status_code == 201
    assert db.get_workspace(workspace) is None


def test_expired_guest_cannot_be_adopted(service):
    client, db, objects, _, _ = service
    workspace = guest(client)
    completed(client, db, objects, workspace)
    expire(db, workspace)
    token = db.create_session(
        ISSUER, "alice", "Alice", None, ORG, 3600, previous_token=client.cookies.get(COOKIE)
    )
    client.cookies.clear()
    client.cookies.set(COOKIE, token)
    assert not db.history(personal(client))
    cleanup_guests(db, objects)
    assert not objects.data


@pytest.mark.parametrize("path,registration", [("/auth/login", False), ("/auth/register", True)])
def test_login_and_registration_use_oidc_pkce(service, path, registration):
    client, _, _, _, _ = service

    def provider(request):
        assert request.url.path.endswith("openid-configuration")
        return httpx.Response(
            200,
            json={
                "issuer": ISSUER,
                "authorization_endpoint": ISSUER + "/authorize",
                "token_endpoint": ISSUER + "/token",
                "jwks_uri": ISSUER + "/certs",
            },
        )

    client.app.state.oauth.keycloak.client_kwargs["transport"] = httpx.MockTransport(provider)
    response = client.get(path, follow_redirects=False)
    params = parse_qs(urlsplit(response.headers["location"]).query)
    assert params.get("prompt") == (["create"] if registration else None)
    assert params["code_challenge_method"] == ["S256"]
    assert params["redirect_uri"] == [ORG + "/auth/callback"]
