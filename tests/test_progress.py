"""Private review decisions, publication, and guest lifetimes."""

import json
from uuid import uuid4

import pytest
from test_guests import expire, guest
from test_service import ISSUER, ORG, personal, sign_in, upload
from test_service import service as service

from ontoreview_web.app import COOKIE
from ontoreview_web.dispatcher import cleanup_guests, process

pytestmark = [
    pytest.mark.integration,
    pytest.mark.enable_socket,
    pytest.mark.allow_hosts(["127.0.0.1"]),
]

ID = "a" * 12
SECOND = "b" * 12
FINGERPRINT = "e" * 64


def assessment(
    service, workspace, iri="https://library.example/", fingerprint=FINGERPRINT, data=b"original"
):
    client, db, objects, _, _ = service
    assert upload(client, workspace, data=data).status_code == 201
    job = db.claim()
    doc = {
        "schema": "ontoreview.evaluation/1",
        "source": {"sha256": job["source_sha256"]},
        "ontology": {"iri": iri},
        "web": {
            "suggestions": [
                {
                    "id": ID,
                    "kind": "U",
                    "fields": [{"name": "title", "kind": "text", "choices": []}],
                    "options": [],
                    "fingerprint": fingerprint,
                },
                {"id": SECOND, "kind": "M", "fields": [], "options": [], "fingerprint": "f" * 64},
            ]
        },
    }
    key = job["source_key"] + ".json"
    objects.data[key] = json.dumps(doc).encode()
    assert db.complete(job["id"], job["lease_token"], key, {})
    return f"/api/workspaces/{workspace}/jobs/{job['id']}"


def change(version=0, status="accepted", **fields):
    entry = {
        "id": ID,
        "fingerprint": FINGERPRINT,
        "status": status,
        "values": {"title": "Private text"},
    }
    return {"version": version, "last": ID, "entries": [entry | fields]}


def submit(client, path, version):
    base, ident = path.split("/jobs/")
    return client.post(
        base + "/analyses",
        json={"profile": "rules", "source_job_id": ident, "review_version": version},
    )


def test_organisation_decisions_private_and_revocable(service):
    client, db, _, memberships, _ = service
    group = {"id": str(uuid4()), "name": "Library"}
    memberships.users = {"alice": [group], "bob": [group]}
    sign_in(client, db)
    workspace = client.get("/api/me").json()["workspaces"][1]["id"]
    path = assessment(service, workspace)
    review = path + "/review"
    history = path.rsplit("/", 1)[0]
    assert client.put(review, json=change()).json() == {"version": 1}
    assert client.get(history).json()["jobs"][0]["review_in_progress"]
    assert client.get(review).headers["cache-control"] == "no-store"
    assert "Private text" not in client.get(path + "/result").text
    sign_in(client, db, "bob")
    assert client.get(review).json()["entries"] == {}
    assert not client.get(history).json()["jobs"][0]["review_in_progress"]
    assert submit(client, path, 1).status_code == 409
    assert client.put(review, json=change(status="future")).status_code == 200
    sign_in(client, db)
    assert client.get(review).json()["future"] == []
    assert "Private text" in client.get(review).text
    memberships.users["alice"] = []
    assert client.get(review).status_code == 404
    assert client.put(review, json=change(1)).status_code == 404
    assert submit(client, path, 1).status_code == 404


def test_incremental_save_conflicts_and_validation(service):
    client, db, objects, _, _ = service
    sign_in(client, db)
    workspace = personal(client)
    path = assessment(service, workspace)
    review = path + "/review"
    assert client.put(review, json=change(values={"title": ""})).status_code == 200
    assert submit(client, path, 1).status_code == 422
    assert client.put(review, json=change()).status_code == 409
    assert client.put(review, json=change(1, fingerprint="d" * 64)).status_code == 409
    assert client.put(review, json=change(1, option=1)).status_code == 422
    assert client.put(review, json=change(1, values={"unknown": "text"})).status_code == 422
    forged = {"field": "definition", "model": "test", "value": "forged", "receipt": "0" * 64}
    assert client.put(review, json=change(1, draft=forged)).status_code == 422
    assert client.put(review, json=change(1)).status_code == 200
    other = {
        "version": 2,
        "last": SECOND,
        "entries": [{"status": "ignored", "id": SECOND, "fingerprint": "f" * 64}],
    }
    assert client.put(review, json=other).status_code == 200
    state = client.get(review).json()
    assert state["last"] == SECOND and state["entries"][ID]["values"]["title"] == "Private text"
    assert submit(client, path, 2).status_code == 409
    job = db.job(workspace, path.split("/")[-1])
    doc = json.loads(objects.data[job["result_key"]])
    doc["web"]["suggestions"][0]["fingerprint"] = "0" * 64
    objects.data[job["result_key"]] = json.dumps(doc).encode()
    assert submit(client, path, 3).status_code == 409
    assert client.get(review).status_code == 409
    assert client.delete(path).status_code == 204
    assert client.get(review).status_code == 404
    with db.pool.connection() as c:
        assert not c.execute("SELECT * FROM review_progress").fetchall()


def test_ignoring_once_future_scope_and_guest_transfer(service):
    client, db, _, _, _ = service
    workspace = guest(client)
    path = assessment(service, workspace)
    assert client.put(path + "/review", json=change(status="ignored")).status_code == 200
    same = assessment(service, workspace)
    assert client.get(same + "/review").json()["future"] == []
    assert client.put(path + "/review", json=change(1, "future")).status_code == 200
    token = db.create_session(
        ISSUER, "alice", "Alice", None, ORG, 3600, previous_token=client.cookies.get(COOKIE)
    )
    client.cookies.clear()
    client.cookies.set(COOKIE, token)
    target = personal(client)
    assert client.get(path + "/review").status_code == 404
    moved = path.replace(workspace, target) + "/review"
    assert "Private text" in client.get(moved).text
    assert client.get(moved).json()["future"] == [ID]
    for params, expected in [
        ({"data": b"new input"}, [ID]),
        ({"iri": "https://other.example/"}, []),
        ({"fingerprint": "1" * 64}, []),
    ]:
        other = assessment(service, target, **params)
        assert client.get(other + "/review").json()["future"] == expected
    assert (
        client.put(
            same.replace(workspace, target) + "/review", json=change(status="editing")
        ).status_code
        == 200
    )
    assert client.get(moved).json()["future"] == []


@pytest.mark.parametrize("end", ["logout", "expiry"])
def test_guest_progress_and_preferences_removed(service, end):
    client, db, objects, _, _ = service
    workspace = guest(client)
    review = assessment(service, workspace) + "/review"
    assert client.put(review, json=change(status="future")).status_code == 200
    if end == "logout":
        assert client.post("/auth/logout", follow_redirects=False).status_code == 303
    else:
        expire(db, workspace)
    assert client.get(review).status_code == 401
    cleanup_guests(db, objects)
    with db.pool.connection() as c:
        assert not c.execute("SELECT * FROM review_progress").fetchall()
        assert not c.execute("SELECT * FROM review_ignores").fetchall()


def test_failed_build_and_newer_edits_survive_publication(service):
    client, db, objects, _, settings = service
    sign_in(client, db)
    workspace = personal(client)
    original = b"unchanged source"
    path = assessment(service, workspace, data=original)
    review = path + "/review"
    job = db.job(workspace, path.split("/")[-1])
    with db.pool.connection() as c:
        c.execute(
            "UPDATE jobs SET options=%s WHERE id=%s",
            (json.dumps({"build": {"output": "single"}}), job["id"]),
        )
    assert client.put(review, json=change()).status_code == 200

    class Worker:
        artifacts = []

        def run(self, run, data):
            assert data == original
            assert run["options"]["fixes"][0]["values"]["title"] == "Private text"
            doc = {
                "schema": "ontoreview.evaluation/1",
                "source": {"sha256": run["source_sha256"]},
                "web": {"revision": {"name": "ontology-v1.ttl"}, "artifacts": self.artifacts},
            }
            return json.dumps(doc).encode(), {}

        def delete(self, run):
            pass

    worker = Worker()
    assert submit(client, path, 1).status_code == 201
    running = db.claim()
    db.fail(running["id"], running["lease_token"], "assessment_failed")
    assert "Private text" in client.get(review).text
    worker.artifacts.append({"name": "ontology-v1.ttl", "data": "dHRs"})
    assert submit(client, path, 1).status_code == 201
    process(db.claim(), db, objects, worker, settings)
    assert "Private text" in client.get(review).text
    worker.artifacts.append({"name": "ontology.html", "data": "aHRtbA=="})
    assert submit(client, path, 1).status_code == 201
    assert client.put(review, json=change(1)).status_code == 200
    process(db.claim(), db, objects, worker, settings)
    assert "Private text" in client.get(review).text
    assert submit(client, path, 2).status_code == 201
    process(db.claim(), db, objects, worker, settings)
    state = client.get(review).json()
    assert state["finished"] and not state["entries"]
    assert client.put(review, json=change(2)).status_code == 409
    assert objects.data[job["source_key"]] == original
