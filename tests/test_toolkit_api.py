"""Authorization, bounded configuration and export delivery for workspaces."""

import base64
import json

import pytest
from test_service import personal, sign_in
from test_service import service as service

pytestmark = [
    pytest.mark.integration,
    pytest.mark.enable_socket,
    pytest.mark.allow_hosts(["127.0.0.1"]),
]


def test_options_and_private_attachments(service):
    client, db, objects, _, _ = service
    assert client.get("/api/build-options").status_code == 401
    sign_in(client, db)
    catalog = client.get("/api/build-options").json()
    assert catalog["outputs"]["site"] == "Website" and catalog["formats"][".yaml"] == "linkml"
    assert catalog["rules"]["OR010"]["title"]
    workspace = personal(client)
    path = f"/api/workspaces/{workspace}"
    options = {"output": "single", "reasoner": "elk", "rules": {"OR010": "warning"}}

    def send(data):
        return client.post(
            path + "/jobs?filename=demo.yaml",
            content=b"test",
            headers={"X-OntoReview-Options": json.dumps(data)},
        )

    assert send({"load_imports": True}).status_code == 422
    assert send({"output": "shell"}).status_code == 422
    assert db.claim() is None
    response = send(options)
    assert response.status_code == 201
    assert response.json()["output"] == "single"
    assert "options" not in response.json()
    job = db.claim()
    assert job["options"]["build"] == options
    key = job["source_key"] + ".result.json"
    files = [
        {"name": "ontology.html", "bytes": 3, "data": base64.b64encode(b"abc").decode()},
        {"name": "../unknown", "bytes": 3, "data": "YWJj"},
    ]
    objects.data[key] = json.dumps(
        {"schema": "ontoreview.evaluation/1", "web": {"artifacts": files}}
    ).encode()
    assert db.complete(job["id"], job["lease_token"], key, {})
    root = path + "/jobs/" + str(job["id"])
    assert "data" not in client.get(root + "/result").json()["web"]["artifacts"][0]
    response = client.get(root + "/artifacts/0")
    assert response.content == b"abc"
    assert response.headers["content-disposition"] == 'attachment; filename="ontology.html"'
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in response.headers["cache-control"]
    for index in ("-1", "1", "2"):
        assert client.get(root + "/artifacts/" + index).status_code == 404
    body = {
        "profile": "rules",
        "source_job_id": str(job["id"]),
        "options": {
            "fixes": [{"id": "a" * 12, "fingerprint": "f" * 64, "values": {"title": "Private"}}]
        },
    }
    response = client.post(path + "/analyses", json=body)
    assert response.status_code == 201 and "Private" not in response.text
    edit = db.claim()
    assert edit["options"]["build"] == options
    assert edit["options"]["fixes"][0]["values"]["title"] == "Private"
    db.fail(edit["id"], edit["lease_token"], "assessment_failed")
    assert "fixes" not in db.job(workspace, edit["id"])["options"]
    sign_in(client, db, "bob")
    assert client.get(root + "/artifacts/0").status_code == 404
    assert client.post(path + "/analyses", json=body).status_code == 404
