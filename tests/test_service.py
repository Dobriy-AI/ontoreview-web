"""Service behaviour against real PostgreSQL, with external identity/storage doubles."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from ontoreview_web.app import COOKIE, create_app
from ontoreview_web.database import Database
from ontoreview_web.settings import Settings

pytestmark = [
    pytest.mark.integration,
    pytest.mark.enable_socket,
    pytest.mark.allow_hosts(["127.0.0.1"]),
]
ORG = "https://ontoreview.org"
NET = "https://ontoreview.net"
ISSUER = "https://identity.example/realms/research"
DATA = b"@prefix owl: <http://www.w3.org/2002/07/owl#> . <urn:test> a owl:Ontology ."


class MemoryObjects:
    def __init__(self):
        self.data = {}
        self.fail_put = False
        self.fail_delete = False

    def put(self, key, file, content_type=None):
        self.data[key] = file.read()
        if self.fail_put:
            raise TimeoutError("private storage internals must not escape")

    def delete(self, key):
        if self.fail_delete:
            raise TimeoutError()
        self.data.pop(key, None)

    def read(self, key, limit):
        data = self.data[key]
        if len(data) > limit:
            raise ValueError("Object exceeds limit")
        return data

    def download_url(self, key):
        return "https://storage.example/signed-download"


class Memberships:
    configured = True

    def __init__(self):
        self.users = {}

    def for_user(self, subject):
        return self.users.get(subject, [])

    def close(self):
        pass


@pytest.fixture
def service(tmp_path):
    url = os.environ.get("ONTOWEB_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set ONTOWEB_TEST_DATABASE_URL to a disposable PostgreSQL database")
    # A dedicated disposable database is mandatory. Never truncate arbitrary configured databases.
    assert conninfo_to_dict(url)["dbname"] == "ontoreview_test"
    db = Database(url)
    db.open()
    db.migrate()
    with db.pool.connection() as c:
        c.execute(
            "TRUNCATE sessions, jobs, pages_publications, workspaces, draft_usage, review_progress, review_ignores, draft_candidates, external_results, external_usage"
        )
        c.execute("UPDATE external_services SET enabled=false")
    db.close()
    db = Database(url)
    settings = Settings(
        database_url=url,
        session_secret="test-secret-" * 4,
        public_origins=[ORG, NET],
        issuer=ISSUER,
        oidc_client_id="ontoreview",
        oidc_client_secret="test-client-secret",
        environment="production",
        scratch_dir=tmp_path / "scratch",
    )
    objects, memberships = MemoryObjects(), Memberships()
    app = create_app(settings, database=db, storage=objects, organisations=memberships)
    with TestClient(app, base_url=ORG, headers={"Origin": ORG}) as client:
        yield client, db, objects, memberships, settings


def sign_in(client, db, subject="alice", origin=ORG):
    token = db.create_session(
        ISSUER, subject, subject.title(), subject + "@example.org", origin, 3600
    )
    client.cookies.set(COOKIE, token)
    return token


def personal(client):
    return client.get("/api/me").json()["workspaces"][0]["id"]


def upload(client, workspace, data=DATA, name="example.ttl"):
    return client.post(f"/api/workspaces/{workspace}/jobs", params={"filename": name}, content=data)


def test_unsigned_requests_and_spoofed_identity_are_rejected(service):
    client, db, _, _, _ = service
    assert client.get("/api/me", headers={"X-User-Id": "alice"}).status_code == 401
    assert client.get("/api/me", headers={"Host": "attacker.example"}).status_code == 400
    assert client.post("/auth/logout", headers={"Origin": NET}).status_code == 403
    sign_in(client, db)
    assert (
        client.post("/auth/logout", headers={"Origin": "https://attacker.example"}).status_code
        == 403
    )


def test_domains_share_data_but_sessions_are_bound_to_their_origin(service):
    client, db, _, _, _ = service
    sign_in(client, db)
    workspace = personal(client)
    assert client.get(NET + "/api/me").status_code == 401
    sign_in(client, db, origin=NET)
    response = client.get(NET + "/api/me")
    assert response.status_code == 200
    assert response.json()["workspaces"][0]["id"] == workspace
    assert client.get("/api/me").status_code == 401


def test_upload_history_survives_new_database_connection(service):
    client, db, objects, _, settings = service
    sign_in(client, db)
    workspace = personal(client)
    response = upload(client, workspace)
    assert response.status_code == 201, response.text
    job = response.json()
    assert job["state"] == "queued"
    assert job["source_sha256"] == sha256(DATA).hexdigest()
    assert list(objects.data.values()) == [DATA]
    assert not list(settings.scratch_dir.iterdir())
    assert upload(client, workspace).status_code == 429
    second = Database(settings.database_url.get_secret_value())
    second.open()
    try:
        assert str(second.history(workspace)[0]["id"]) == job["id"]
    finally:
        second.close()
    assert "source_key" not in job and "lease_token" not in job


def test_other_user_cannot_read_download_delete_or_upload(service):
    client, db, _, _, _ = service
    sign_in(client, db)
    workspace = personal(client)
    job = upload(client, workspace).json()["id"]
    sign_in(client, db, "bob")
    base = f"/api/workspaces/{workspace}/jobs"
    assert client.get(base).status_code == 404
    assert client.get(base + "/" + job).status_code == 404
    assert client.get(base + "/" + job + "/result").status_code == 404
    assert (
        client.post(
            f"/api/workspaces/{workspace}/analyses", json={"profile": "rules", "source_job_id": job}
        ).status_code
        == 404
    )
    assert (
        client.get(base + "/" + job + "/download/input", follow_redirects=False).status_code == 404
    )
    assert client.delete(base + "/" + job).status_code == 404
    assert upload(client, workspace).status_code == 404


def test_membership_is_rechecked_after_revocation(service):
    client, db, _, memberships, _ = service
    shared = {"id": str(uuid4()), "name": "Research group"}
    memberships.users = {"alice": [shared], "bob": [shared]}
    sign_in(client, db)
    workspace = client.get("/api/me").json()["workspaces"][1]["id"]
    upload(client, workspace)
    sign_in(client, db, "bob")
    url = f"/api/workspaces/{workspace}/jobs"
    assert client.get(url).status_code == 200
    memberships.users["bob"] = []
    assert client.get(url).status_code == 404


def test_failed_storage_write_cleans_up_and_does_not_enqueue(service):
    client, db, objects, _, settings = service
    sign_in(client, db)
    workspace = personal(client)
    objects.fail_put = True
    response = upload(client, workspace)
    assert response.status_code == 503
    assert "private storage" not in response.text
    assert not objects.data
    assert db.history(workspace)[0]["state"] == "failed"
    assert not list(settings.scratch_dir.iterdir())


def test_size_empty_and_filename_limits(service):
    client, db, objects, _, settings = service
    settings.max_upload_bytes = 32
    sign_in(client, db)
    workspace = personal(client)
    assert upload(client, workspace, name="../example.ttl").status_code == 400
    assert upload(client, workspace, name="example.zip").status_code == 415
    assert upload(client, workspace).status_code == 413
    assert upload(client, workspace, data=b"").status_code == 400
    assert not objects.data


def test_deletion_retries_after_storage_failure(service):
    client, db, objects, _, _ = service
    sign_in(client, db)
    workspace = personal(client)
    ident = upload(client, workspace).json()["id"]
    endpoint = f"/api/workspaces/{workspace}/jobs/{ident}"
    objects.fail_delete = True
    assert client.delete(endpoint).status_code == 503
    assert client.get(endpoint).status_code == 404
    objects.fail_delete = False
    assert client.delete(endpoint).status_code == 204
    assert not objects.data
    with db.pool.connection() as c:
        assert c.execute("SELECT 1 FROM jobs WHERE id=%s", (ident,)).fetchone() is None


def test_queue_claim_is_atomic_and_completion_rejects_stale_lease(service):
    client, db, _, _, _ = service
    sign_in(client, db)
    workspace = personal(client)
    upload(client, workspace)
    with ThreadPoolExecutor(max_workers=2) as executor:
        claims = list(executor.map(lambda _: db.claim(), range(2)))
    claimed = [r for r in claims if r]
    assert len(claimed) == 1
    job = claimed[0]
    assert not db.complete(job["id"], uuid4(), "result.json", {})
    assert db.complete(job["id"], job["lease_token"], "result.json", {"raw_findings": 2})
    assert not db.complete(job["id"], job["lease_token"], "different.json", {})


def test_logout_invalidates_server_session(service):
    client, db, _, _, _ = service
    token = sign_in(client, db)
    assert client.post("/auth/logout", follow_redirects=False).status_code == 303
    client.cookies.set(COOKIE, token)
    assert client.get("/api/me").status_code == 401


@pytest.mark.parametrize("origin", [ORG, NET])
@pytest.mark.parametrize("guest_start", [False, True])
@pytest.mark.parametrize(
    "fault",
    [None, "state", "nonce", "audience", "issuer", "expired", "signature", "unverified_email"],
)
def test_oidc_callback_verifies_signed_identity_and_pkce(service, origin, fault, guest_start):
    import time
    from base64 import urlsafe_b64encode
    from urllib.parse import parse_qs, urlsplit

    import httpx
    from joserfc import jwt
    from joserfc.jwk import RSAKey

    client, db, objects, _, _ = service
    guest_workspace = None
    if guest_start:
        assert (
            client.post(
                origin + "/auth/guest", headers={"Origin": origin}, follow_redirects=False
            ).status_code
            == 303
        )
        guest_workspace = client.get(origin + "/api/me").json()["workspaces"][0]["id"]
        guest_token = client.cookies.get(COOKIE)
        # A queued job must survive a successful sign-in without changing its storage key.
        response = client.post(
            origin + f"/api/workspaces/{guest_workspace}/jobs?filename=guest.ttl",
            headers={"Origin": origin},
            content=DATA,
        )
        assert response.status_code == 201
        guest_job = response.json()["id"]
        source_key = db.job(guest_workspace, guest_job)["source_key"]
    key = RSAKey.generate_key(parameters={"kid": "test-signing-key"})
    authorization = {}
    exchanges = []

    def provider(request):
        path = request.url.path
        if path.endswith("openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": ISSUER + "/authorize",
                    "token_endpoint": ISSUER + "/token",
                    "jwks_uri": ISSUER + "/certs",
                    "id_token_signing_alg_values_supported": ["RS256"],
                },
            )
        if path.endswith("/certs"):
            return httpx.Response(200, json={"keys": [key.as_dict(private=False)]})
        assert path.endswith("/token")
        form = parse_qs(request.content.decode())
        exchanges.append(form)
        challenge = (
            urlsafe_b64encode(sha256(form["code_verifier"][0].encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        assert challenge == authorization["code_challenge"][0]
        assert form["redirect_uri"] == [origin + "/auth/callback"]
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "sub": "oidc-user",
            "aud": "ontoreview",
            "iat": now,
            "exp": now + 300,
            "nonce": authorization["nonce"][0],
            "name": "Researcher",
            "email": "researcher@example.org",
            "email_verified": True,
        }
        if fault == "nonce":
            claims["nonce"] = "wrong"
        if fault == "audience":
            claims["aud"] = "another-service"
        if fault == "issuer":
            claims["iss"] = "https://wrong.example"
        if fault == "expired":
            claims["exp"] = now - 600
        if fault == "unverified_email":
            claims["email_verified"] = False
        signing_key = (
            RSAKey.generate_key(parameters={"kid": "test-signing-key"})
            if fault == "signature"
            else key
        )
        encoded = jwt.encode({"alg": "RS256", "kid": "test-signing-key"}, claims, signing_key)
        return httpx.Response(
            200,
            json={"access_token": "test-access-token", "token_type": "Bearer", "id_token": encoded},
        )

    client.app.state.oauth.keycloak.client_kwargs["transport"] = httpx.MockTransport(provider)
    response = client.get(origin + "/auth/login", follow_redirects=False)
    assert response.status_code == 302
    authorization.update(parse_qs(urlsplit(response.headers["location"]).query))
    assert authorization["code_challenge_method"] == ["S256"]
    assert authorization["redirect_uri"] == [origin + "/auth/callback"]
    assert authorization["nonce"] and authorization["state"]
    response = client.get(
        origin + "/auth/callback",
        params={
            "code": "one-use-code",
            "state": "wrong" if fault == "state" else authorization["state"][0],
        },
        follow_redirects=False,
    )
    if fault:
        assert response.status_code == (403 if fault == "unverified_email" else 401)
        if guest_start:
            assert client.get(origin + "/api/me").json()["user"]["is_guest"]
            assert db.job(guest_workspace, guest_job)
            assert objects.data[source_key] == DATA
        else:
            assert client.get(origin + "/api/me").status_code == 401
        if fault == "state":
            assert not exchanges
    else:
        assert response.status_code == 303
        assert response.headers["location"] == "/app"
        cookie = next(
            value
            for value in response.headers.get_list("set-cookie")
            if value.startswith(COOKIE + "=")
        )
        assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
        assert "Domain=" not in cookie
        assert client.get(origin + "/api/me").json()["user"]["name"] == "Researcher"
        if guest_start:
            me = client.get(origin + "/api/me").json()
            assert not me["user"]["is_guest"]
            workspace = me["workspaces"][0]["id"]
            assert db.job(workspace, guest_job)["source_key"] == source_key
            assert db.get_workspace(guest_workspace) is None
            assert db.session(guest_token, origin) is None
            assert client.get(origin + f"/api/workspaces/{guest_workspace}/jobs").status_code == 404
            assert (
                client.post(
                    origin + f"/api/workspaces/{workspace}/jobs?filename=another.ttl",
                    headers={"Origin": origin},
                    content=DATA,
                ).status_code
                == 429
            )
        raw = client.cookies.get(COOKIE)
        with db.pool.connection() as c:
            stored = c.execute(
                "SELECT token_hash FROM sessions WHERE subject='oidc-user'"
            ).fetchone()
            assert stored["token_hash"] == sha256(raw.encode()).hexdigest()
        other = NET if origin == ORG else ORG
        client.cookies.set(COOKIE, raw, domain=urlsplit(other).hostname)
        assert client.get(other + "/api/me").status_code == 401


def completed(client, db, objects, workspace, data=DATA):
    response = upload(client, workspace, data=data)
    assert response.status_code == 201
    job = db.claim()
    key = job["source_key"] + ".result.json"
    objects.data[key] = json.dumps({"schema": "ontoreview.evaluation/1", "issues": []}).encode()
    assert db.complete(job["id"], job["lease_token"], key, {})
    return response.json()["id"]


def test_saved_results_and_analyses_enforce_workspace_access_and_quotas(service):
    client, db, objects, memberships, _ = service
    sign_in(client, db)
    workspace = personal(client)
    first = completed(client, db, objects, workspace)
    second = completed(client, db, objects, workspace)
    base = f"/api/workspaces/{workspace}"
    result = client.get(f"{base}/jobs/{first}/result")
    assert result.status_code == 200
    assert result.json()["issues"] == []
    assert result.headers["cache-control"] == "no-store"
    assert (
        client.post(
            base + "/analyses", json={"profile": "compare", "source_job_id": first}
        ).status_code
        == 422
    )
    assert (
        client.post(
            base + "/analyses",
            json={"profile": "compare", "source_job_id": first, "reference_job_id": first},
        ).status_code
        == 422
    )
    response = client.post(
        base + "/analyses",
        json={"profile": "compare", "source_job_id": first, "reference_job_id": second},
    )
    assert response.status_code == 201
    pair = response.json()
    assert pair["profile"] == "compare" and pair["state"] == "queued"
    assert (
        client.post(
            base + "/analyses", json={"profile": "rules", "source_job_id": first}
        ).status_code
        == 429
    )
    # Pair inputs are independent snapshots. Deleting the original leaves the new job usable.
    pair_row = db.job(workspace, pair["id"])
    bundle = json.loads(objects.data[pair_row["source_key"]])
    assert [item["job_id"] for item in bundle["files"]] == [first, second]
    assert client.delete(f"{base}/jobs/{first}").status_code == 204
    assert pair_row["source_key"] in objects.data
    sign_in(client, db, "bob")
    bob = personal(client)
    assert (
        client.post(
            f"/api/workspaces/{bob}/analyses",
            json={"profile": "compare", "source_job_id": second, "reference_job_id": pair["id"]},
        ).status_code
        == 404
    )
    assert client.get(f"{base}/jobs/{second}/result").status_code == 404


def test_rerun_uses_saved_bytes_and_bundled_terms_are_searchable(service):
    client, db, objects, _, _ = service
    assert client.get("/api/terms?q=Person").status_code == 401
    sign_in(client, db)
    workspace = personal(client)
    first = completed(client, db, objects, workspace)
    response = client.post(
        f"/api/workspaces/{workspace}/analyses", json={"profile": "rules", "source_job_id": first}
    )
    assert response.status_code == 201
    job = db.job(workspace, response.json()["id"])
    assert objects.data[job["source_key"]] == DATA
    result = client.get("/api/terms?q=Person")
    assert result.status_code == 200
    page = result.json()
    assert page["total"] > page["limit"] == len(page["terms"])
    second = client.get("/api/terms", params={"q": "Person", "offset": page["limit"]}).json()
    assert second["total"] == page["total"]
    assert second["terms"] and second["terms"] != page["terms"]
    assert all(
        "person" in (row["iri"] + " ".join(row["labels"])).lower()
        for row in page["terms"] + second["terms"]
    )
    # Percent-encoded IRIs occur in the expanded snapshot. A literal percent
    # must only match those rows, never act as a SQL wildcard.
    percent = client.get("/api/terms?q=%25").json()
    assert 0 < percent["total"] < client.get("/api/terms").json()["total"]
    assert all("%" in row["iri"] + " ".join(row["labels"]) for row in percent["terms"])


def test_result_membership_revocation_and_storage_errors_do_not_leak(service):
    client, db, objects, memberships, _ = service
    shared = {"id": str(uuid4()), "name": "Research group"}
    memberships.users = {"alice": [shared], "bob": [shared]}
    sign_in(client, db)
    workspace = client.get("/api/me").json()["workspaces"][1]["id"]
    ident = completed(client, db, objects, workspace)
    path = f"/api/workspaces/{workspace}/jobs/{ident}/result"
    sign_in(client, db, "bob")
    assert client.get(path).status_code == 200
    memberships.users["bob"] = []
    assert client.get(path).status_code == 404
    sign_in(client, db)
    row = db.job(workspace, ident)
    objects.data[row["result_key"]] = b"private storage contents, invalid json"
    response = client.get(path)
    assert response.status_code == 503
    assert "private storage contents" not in response.text
