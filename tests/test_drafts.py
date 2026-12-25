"""Only explicit, authorized requests for an existing field can use a paid draft."""

import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from test_service import personal, sign_in
from test_service import service as service

from ontoreview_web import drafts
from ontoreview_web.database import QueueFull

pytestmark = [
    pytest.mark.integration,
    pytest.mark.enable_socket,
    pytest.mark.allow_hosts(["127.0.0.1"]),
]

TERM = "https://example.org/Book"


def sample():
    return {
        "schema": "ontoreview.evaluation/1",
        "ontology": {"title": "Library", "iri": "https://example.org/"},
        "web": {
            "terms": [{"iri": TERM, "kind": "class", "label": "Book"}],
            "suggestions": [
                {
                    "id": field,
                    "rule": rule,
                    "subject": TERM,
                    "kind": "U",
                    "fields": [{"name": field, "choices": [[TERM, "Book"]]}],
                }
                for rule, field in drafts.FIELDS.items()
            ],
            "artifacts": [{"data": "irrelevant file contents"}],
        },
    }


def setup_job(service):
    client, db, objects, _, settings = service
    sign_in(client, db)
    workspace = personal(client)
    path = f"/api/workspaces/{workspace}/jobs"
    assert client.post(path + "?filename=private.ttl", content=b"raw file").status_code == 201
    job = db.claim()
    key = job["source_key"] + ".json"
    objects.data[key] = json.dumps(sample()).encode()
    assert db.complete(job["id"], job["lease_token"], key, {})
    return f"{path}/{job['id']}/drafts/"


def test_preview_confirmation_and_account_boundaries(service, monkeypatch):
    client, db, _, _, settings = service
    path = setup_job(service)
    url = path + "definition"
    assert client.get(url).status_code == 503
    settings.openai_api_key = SecretStr("test-provider-key")
    calls = []

    def send(url, **kwargs):
        calls.append(kwargs["json"])
        assert url == "https://api.openai.com/v1/chat/completions"
        assert kwargs["headers"]["Authorization"] == "Bearer test-provider-key"
        assert not kwargs["follow_redirects"]
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {"definition": "A written work.", "reason": "Book label."}
                            )
                        },
                    }
                ]
            },
        )

    monkeypatch.setattr(drafts.httpx, "post", send)
    settings.draft_daily_limit = 1
    for field in drafts.FIELDS.values():
        preview = client.get(path + field)
        assert preview.status_code == 200
        assert "Book" in preview.json()["context"]
        assert preview.json()["remaining"] == 1
    assert client.get(path + "other").status_code == 422
    for payload in [{"consent": False}, {"consent": "true"}, {"consent": True, "prompt": "custom"}]:
        assert client.post(url, json=payload).status_code == 422
    assert calls == []
    reply = client.post(url, json={"consent": True})
    assert reply.json()["value"] == "A written work."
    assert reply.json()["remaining"] == 0
    assert "test-provider-key" not in reply.text
    request = calls[0]
    assert request["store"] is False
    assert request["max_completion_tokens"] == 400
    assert request["messages"][1]["content"] == client.get(url).json()["context"]
    assert all(
        text not in json.dumps(request)
        for text in ["raw file", "private.ttl", "irrelevant file contents", "@example.org"]
    )
    sign_in(client, db)
    assert client.post(url, json={"consent": True}).status_code == 429
    sign_in(client, db, subject="bob")
    assert client.post(url, json={"consent": True}).status_code == 404
    assert len(calls) == 1
    client.cookies.clear()
    assert client.get(url).status_code == 401
    client.post("/auth/guest")
    guest = personal(client)
    assert (
        client.post(url.replace(url.split("/")[3], str(guest)), json={"consent": True}).status_code
        == 403
    )


def test_concurrent_daily_reservations_and_reset(service):
    _, db, _, _, settings = service
    settings.draft_daily_limit = 3
    settings.draft_site_limit = 4

    def use(subject):
        try:
            return db.draft_allowance({"issuer": "one", "subject": subject}, settings, reserve=True)
        except QueueFull:
            return -1

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(use, ["alice"] * 10))
    assert sorted(results) == [-1] * 7 + [0, 1, 2]
    assert use("bob") == 0
    assert use("mary") == -1
    with db.pool.connection() as c:
        c.execute("UPDATE draft_usage SET day=day-1")
    assert use("alice") == 2


def test_draft_validation_and_limits(monkeypatch):
    doc = sample()
    draft = drafts.prepare(doc, "domain")
    assert draft.choices == {TERM: "Book"}

    def invalid(url, **_):
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {"domain": "https://unknown.example", "reason": "invalid"}
                            )
                        },
                    }
                ]
            },
        )

    monkeypatch.setattr(drafts.httpx, "post", invalid)
    with pytest.raises(HTTPException) as error:
        drafts.generate(draft, SecretStr("unused"))
    assert error.value.status_code == 502
    doc["web"]["terms"][0]["label"] = "a" * 8000
    with pytest.raises(HTTPException) as error:
        drafts.prepare(doc, "definition")
    assert error.value.status_code == 422
    doc["web"]["revision"] = {"name": "changed.ttl"}
    with pytest.raises(HTTPException):
        drafts.prepare(doc, "description")
