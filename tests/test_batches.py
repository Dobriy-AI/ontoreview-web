"""Only an explicitly previewed subset is sent, one attempt per confirmed step."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from test_guests import guest
from test_service import personal, sign_in, upload
from test_service import service as service
from test_toolkit import FIXTURE, decision, files, run

from ontoreview_web import drafts

pytestmark = [
    pytest.mark.integration,
    pytest.mark.enable_socket,
    pytest.mark.allow_hosts(["127.0.0.1"]),
]

SOURCE = FIXTURE.with_name("drafts.ttl")


@pytest.fixture(scope="module")
def result():
    return run(SOURCE)


@pytest.fixture
def batch(service, monkeypatch, result):
    client, db, objects, _, settings = service
    settings.openai_api_key = SecretStr("local-stub")
    calls = []

    def generate(plan, key):
        calls.append(plan.context)
        if "Magazine" in plan.context:
            raise HTTPException(502, "No usable draft was returned.")
        return dict(field=plan.field, value="A publication.", label="A publication.", reason="Test")

    monkeypatch.setattr(drafts, "generate", generate)
    sign_in(client, db)
    workspace = personal(client)
    assert upload(client, workspace, data=SOURCE.read_bytes()).status_code == 201
    job = db.claim()
    key = job["source_key"] + ".json"
    objects.data[key] = json.dumps(result).encode()
    assert db.complete(job["id"], job["lease_token"], key, {})
    web = result["web"]
    ids = {
        x["subject"].split("/")[-1]: x["id"]
        for x in web["suggestions"] + web["refinements"]
        if x["rule"] in {"FX010", "OR011"}
    }
    return f"/api/workspaces/{workspace}/jobs/{job['id']}", ids, calls


def test_shortfall_and_racing_tabs(service, batch):
    client, db, _, _, settings = service
    path, ids, calls = batch
    url = path + "/draft-batch/"
    settings.draft_daily_limit = 2
    five = list(ids.values())[:5]
    preview = client.post(url + "preview", json={"ids": five}).json()
    assert len(preview["items"]) == 5
    assert (preview["remaining"], preview["shortfall"], preview["ticket"]) == (2, 3, None)
    assert client.post(url + "preview", json={"ids": list(ids.values())}).status_code == 422
    assert client.post(url + "preview", json={"ids": [five[0]] * 2}).status_code == 422
    ticket = client.post(url + "preview", json={"ids": five[:2]}).json()["ticket"]
    rival = client.post(url + "preview", json={"ids": five[2:4]}).json()["ticket"]
    for body in [
        {"ticket": ticket, "consent": False},
        {"ticket": ticket, "consent": "true"},
        {"ticket": "fake", "consent": True},
        {"consent": True},
    ]:
        assert client.post(url + "next", json=body).status_code == 422
    assert not calls

    def send(token):
        return client.post(url + "next", json={"ticket": token, "consent": True})

    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(send, [ticket, ticket]))
    assert sorted(r.status_code for r in replies) == [200, 409]
    assert send(rival).status_code == 429
    assert len(calls) == 1
    assert send(next(r for r in replies if r.is_success).json()["ticket"]).json()["remaining"] == 0
    assert len(calls) == 2
    sign_in(client, db, "other")
    assert send(ticket).status_code in {403, 404}
    client.cookies.clear()
    guests = guest(client)
    guest_url = url.replace(path.split("/")[3], guests)
    assert client.post(guest_url + "preview", json={"ids": five}).status_code == 403
    assert (
        client.post(guest_url + "next", json={"ticket": ticket, "consent": True}).status_code == 403
    )
    assert len(calls) == 2


def test_partial_failure_recovery_and_acceptance(service, batch, result):
    client, db, _, _, _ = service
    path, ids, calls = batch
    url = path + "/draft-batch/"
    keys = [ids[k] for k in ("Book", "Magazine", "Chapter", "Author")]
    preview = client.post(url + "preview", json={"ids": keys}).json()
    assert "A thing to read." in preview["items"][0]["context"]
    ticket = preview["ticket"]
    for index, key in enumerate(keys[:3]):
        answer = client.post(url + "next", json={"ticket": ticket, "consent": True}).json()
        assert answer["id"] == key
        assert ("error" in answer) == (index == 1)
        assert answer["remaining"] == 19 - index
        ticket = answer["ticket"]
    # Stop before the last item. A second session resumes the successful responses only.
    sign_in(client, db)
    assert client.get(path.rsplit("/", 1)[0]).json()["jobs"][0]["review_in_progress"]
    review = path + "/review"
    saved = client.get(review).json()
    assert saved["entries"] == {} and set(saved["pending"]) == {keys[0], keys[2]}
    assert len(calls) == 3
    discarded = {"id": keys[2], "receipt": saved["pending"][keys[2]]["receipt"]}
    assert client.post(url + "discard", json=discarded).status_code == 200
    assert client.post(url + "discard", json=discarded).status_code == 409
    draft = saved["pending"][keys[0]]
    item = result["web"]["refinements"][0]
    entry = decision(item, {"definition": "An edited publication."}) | {"status": "accepted"}
    change = {"version": 0, "last": item["id"], "entries": [entry]}
    assert client.put(review, json=change).status_code == 422
    entry["draft"] = {k: draft[k] for k in ["field", "value", "receipt", "model"]}
    entry["status"] = "editing"
    assert client.put(review, json=change).status_code == 200
    assert client.get(review).json()["pending"] == {}
    publish = path.split("/jobs/")[0] + "/analyses"
    request = dict(profile="rules", source_job_id=path.split("/")[-1], review_version=1)
    assert client.post(publish, json=request).status_code == 422
    change["version"] = 1
    entry["status"] = "accepted"
    assert client.put(review, json=change).status_code == 200
    request["review_version"] = 2
    assert client.post(publish, json=request).status_code == 201
    fixes = db.claim()["options"]["fixes"]
    assert len(fixes) == 1 and fixes[0]["attribution"]["edited"]
    output = files(run(SOURCE, fixes=fixes)["web"])
    record = json.loads(output["ontology-v1.fixes.json"])["applied"][0]
    assert record["edited"] and record["ai_assisted"]
    assert record["made_by"]["provider"] == "openai"
    assert record["made_by"]["model"] == drafts.MODEL
    assert b'"An edited publication."@en' in output["ontology-v1.ttl"]
    assert b"A thing to read." not in output["ontology-v1.ttl"]
    assert b"A thing to read." in SOURCE.read_bytes()
    assert len(calls) == 3
