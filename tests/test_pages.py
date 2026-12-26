"""Only the browser contacts GitHub. Receipts belong to one user and one website run."""

import json
from uuid import uuid4

import pytest
from test_guests import guest
from test_service import completed, personal, sign_in
from test_service import service as service

pytestmark = [
    pytest.mark.integration,
    pytest.mark.enable_socket,
    pytest.mark.allow_hosts(["127.0.0.1"]),
]

RECEIPT = {
    "repository": "reader/atlas",
    "branch": "gh-pages",
    "revision": "a" * 40,
    "status": "building",
}


def site(client, db, objects, workspace):
    job = completed(client, db, objects, workspace)
    path = f"/api/workspaces/{workspace}/jobs/{job}/publications"
    assert client.get(path).status_code == 409
    assert client.put(path, json=RECEIPT).status_code == 409
    key = db.job(workspace, job)["result_key"]
    data = json.loads(objects.data[key])
    data["web"] = {"artifacts": [{"name": "quality.html"}, {"name": "site.zip", "data": "UEs="}]}
    objects.data[key] = json.dumps(data).encode()
    return path


@pytest.mark.parametrize("as_guest", [True, False])
def test_isolated_pages_and_version_history(service, as_guest):
    client, db, objects, _, _ = service
    assert client.get("/publish", follow_redirects=False).status_code == 303
    if as_guest:
        workspace = guest(client)
    else:
        sign_in(client, db)
        workspace = personal(client)
    page = client.get("/publish")
    assert page.status_code == 200 and 'type="password"' in page.text
    for name in ("/publish", "/assets/publish.html"):
        csp = client.get(name).headers["content-security-policy"]
        assert "https://api.github.com" in csp
        assert "featurehub" not in csp and "matomo" not in csp
        assert "form-action 'none'" in csp
    path = site(client, db, objects, workspace)
    assert client.get(path).json() == {"artifact": 1, "history": []}
    assert (
        client.put(path, json=RECEIPT, headers={"Origin": "https://other.invalid"}).status_code
        == 403
    )
    assert client.put(path, json=RECEIPT).status_code == 200
    updated = client.put(path, json=RECEIPT | {"status": "live"}).json()["history"]
    assert len(updated) == 1 and updated[0]["status"] == "live"
    jobs = f"/api/workspaces/{workspace}/jobs"
    assert client.get(jobs).json()["jobs"][0]["publication"] == RECEIPT | {"status": "live"}
    for i in range(22):
        assert client.put(path, json=RECEIPT | {"revision": f"{i:040x}"}).status_code == 200
    assert len(client.get(path).json()["history"]) == 20
    client.cookies.clear()
    assert client.get(path).status_code == 401
    sign_in(client, db, "other")
    assert client.get(path).status_code == 404
    assert client.put(path, json=RECEIPT).status_code == 404


def test_private_receipts_and_revoked_membership(service):
    client, db, objects, memberships, _ = service
    shared = {"id": str(uuid4()), "name": "Test group"}
    memberships.users = {"alice": [shared], "bob": [shared]}
    sign_in(client, db)
    workspace = client.get("/api/me").json()["workspaces"][1]["id"]
    path = site(client, db, objects, workspace)
    assert client.put(path, json=RECEIPT).status_code == 200
    sign_in(client, db, "bob")
    assert client.get(path).json()["history"] == []
    assert client.get(f"/api/workspaces/{workspace}/jobs").json()["jobs"][0]["publication"] is None
    memberships.users["bob"] = []
    assert client.get(path).status_code == 404
    assert client.put(path, json=RECEIPT).status_code == 404
    sign_in(client, db)
    assert client.delete(path.removesuffix("/publications")).status_code == 204
    with db.pool.connection() as conn:
        assert not conn.execute("SELECT 1 FROM pages_publications").fetchone()


def test_reject_unsafe_destinations_and_unexpected_fields(service):
    client, db, objects, _, _ = service
    path = site(client, db, objects, guest(client))
    for edit in [
        {"repository": "https://example.org"},
        {"repository": "example/.."},
        {"branch": "../../main"},
        {"revision": "invalid"},
        {"status": "unknown"},
        {"token": "unexpected"},
        {"url": "https://example.org"},
    ]:
        assert client.put(path, json=RECEIPT | edit).status_code == 422
    assert client.get(path).json()["history"] == []
