"""Parity with the pinned integrations, bounded transport and separate consent."""

import io
import json
import socket
import subprocess
from unittest.mock import Mock, patch

import pytest
from ontoreview.quality_checks import oops
from ontoreview.quality_checks.iri import http, providers
from rdflib import Graph
from test_guests import guest
from test_service import personal, sign_in, upload
from test_service import service as service
from test_toolkit import FIXTURE, run

from ontoreview_web import external
from ontoreview_web import external_runner as runner
from ontoreview_web.external_inputs import QUERY, eligible, prepare

SOURCE = FIXTURE.with_name("external.ttl")
OOPS_RDF = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:o="http://www.oeg-upm.net/oops#">
<o:pitfall rdf:about="urn:one"><o:hasCode>P10</o:hasCode><o:hasName>Disjointness</o:hasName>
<o:hasImportanceLevel>Important</o:hasImportanceLevel></o:pitfall></rdf:RDF>"""


@pytest.fixture(scope="module")
def result():
    return run(SOURCE)


@pytest.mark.parametrize("robot", [False, True])
def test_oops_matches_original_request_and_findings(monkeypatch, robot):
    graph = Graph().parse(SOURCE)
    original = Mock(return_value=io.BytesIO(OOPS_RDF))
    monkeypatch.setattr("ontoreview.netstate.probe", lambda url: True)
    monkeypatch.setattr("urllib.request.urlopen", original)
    report = oops.run_oops(graph, skip=oops.ROBOT_COVERED if robot else None)
    request = Mock(return_value=(OOPS_RDF, "application/rdf+xml"))
    monkeypatch.setattr(runner, "request", request)
    outcome = runner.check({"kind": "oops", "xml": graph.serialize(format="xml"), "robot": robot})
    assert original.call_args.args[0].data == request.call_args.kwargs["body"]
    item = report.items[0]
    assert outcome["rows"] == [[f"{item.code} ({item.severity}) {item.name}", ""]]


def test_iri_ols_and_endpoint_parity(monkeypatch, result):
    choices = external.choices(result)
    target = choices["iri"][0]
    url = target["url"]
    reply = (SOURCE.read_bytes(), "text/turtle")
    monkeypatch.setattr(http, "fetch", lambda *a: ({"final_url": url}, reply[0]))
    monkeypatch.setattr(runner, "request", lambda *a, **kw: reply)
    assert http.resolve_ontology_iri(url, 1, 10000)["identity"] == "match"
    assert runner.check(target)["message"] == "Matching ontology IRI."
    term = next(t for t in choices["ols"] if "GO_0008150" in t["url"])
    hit = {"iri": term["url"], "label": "Test", "is_obsolete": True}
    monkeypatch.setattr(providers, "get_json", lambda *a: hit)
    record, _ = providers.OLSProvider().lookup(term["url"], term["roles"])
    request = Mock(return_value=(json.dumps(hit).encode(), "application/json"))
    monkeypatch.setattr(runner, "request", request)
    rows = runner.check(term)["rows"]
    assert rows[0][1] == record["labels"][0]
    assert rows[1][1].lower() == record["status"]
    assert request.call_args.kwargs["params"] == {"iri": term["url"]}
    dump, sparql = choices["endpoints"]
    assert runner.check(dump)["state"] == "completed"
    request.assert_called_with(dump["url"], method="HEAD")
    assert runner.check(sparql)["state"] == "completed"
    request.assert_called_with(sparql["url"], params={"query": QUERY})


@pytest.mark.parametrize(
    "bad",
    [
        "http://example.org",
        "https://x:y@example.org/",
        "https://example.org:8080",
        "https://localhost",
        "https://127.0.0.1",
        "https://[::1]",
        "https://example.org/?key=x",
        "https://abc.org\n/test",
        "https://example.org\\path",
    ],
)
def test_unapproved_addresses(bad):
    assert not eligible(bad)


def test_refuse_mixed_dns_answers_before_connect(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a: [(0, 0, 0, "", (addr, 443)) for addr in ["93.184.216.34", "10.0.0.3"]],
    )
    with patch("socket.create_connection") as connect, pytest.raises(runner.Failure):
        runner.request("https://example.org")
    connect.assert_not_called()


@pytest.mark.parametrize(
    ("status", "reason"), [(301, "Redirects"), (429, "rate limit"), (503, "503"), (200, "2 MiB")]
)
def test_bounded_provider_failures(status, reason):
    with patch.object(runner, "PinnedHTTPS") as conn:
        reply = conn.return_value.getresponse.return_value.__enter__.return_value
        reply.status = status
        reply.headers = {}
        reply.read.return_value = b"x" * (2 * 1024**2 + 1)
        outcome = runner.check({"kind": "iri", "url": "https://example.org"})
        assert outcome["state"] == "failed" and reason in outcome["message"]
        conn.return_value.request.assert_called_once()


def test_timeout_and_malformed_replies(monkeypatch):
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("runner", 24)) as run_child:
        assert "timed out" in external.execute({})["message"]
        assert "ONTOWEB_DATABASE_URL" not in run_child.call_args.kwargs["env"]
    monkeypatch.setattr(runner, "request", Mock(side_effect=TimeoutError()))
    assert "timed out" in runner.check({"kind": "iri", "url": "https://example.org"})["message"]
    for raw in [b"<html>Error</html>", b"<!DOCTYPE x>", b"not RDF"]:
        monkeypatch.setattr(runner, "request", lambda *a, **kw: (raw, "text/plain"))
        assert runner.check({"kind": "oops", "xml": "x", "robot": False})["state"] == "failed"


def test_oversized_xml_skips_only_scan():
    graph = Graph().parse(SOURCE)
    graph.parse(data='<urn:a> <urn:b> "' + "a" * 1024**2 + '" .', format="ttl")
    data = prepare(graph, "")
    assert data["iri"] and "xml" not in data


@pytest.mark.integration
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
class TestConsent:
    @pytest.fixture
    def installed(self, service, result, monkeypatch):
        client, db, objects, _, _ = service
        execute = Mock(return_value=external.failed("Provider timed out."))
        monkeypatch.setattr(external, "execute", execute)
        sign_in(client, db)
        ws = personal(client)
        assert upload(client, ws, data=SOURCE.read_bytes()).status_code == 201
        job = db.claim()
        key = job["source_key"] + ".json"
        objects.data[key] = json.dumps(result).encode()
        assert db.complete(job["id"], job["lease_token"], key, {})
        return f"/api/workspaces/{ws}/jobs/{job['id']}", execute

    def test_preview_binding_no_attempt_without_consent(self, service, installed, monkeypatch):
        client, db, *_ = service
        base, execute = installed
        original = client.get(base + "/result").json()
        assert "external_inputs" not in original["web"]
        path = base + "/external"
        choice = {"service": "oops", "target": 0}
        assert client.post(path + "/preview", json=choice).status_code == 409
        with db.pool.connection() as c:
            c.execute("UPDATE external_services SET enabled=true")
        assert client.get(path).json()["recent"] == []
        assert (
            client.post(path + "/preview", json=choice | {"url": "https://example.org"}).status_code
            == 422
        )
        preview = client.post(path + "/preview", json=choice).json()
        assert "GO_0008150" in preview["content"]
        body = choice | {"ticket": preview["ticket"], "consent": True}
        for change in (
            {"consent": False},
            {"consent": "yes"},
            {"service": "iri"},
            {"target": 1},
            {"ticket": "bad"},
        ):
            assert client.post(path + "/run", json=body | change).status_code in {409, 422}
        with patch("itsdangerous.timed.TimestampSigner.get_timestamp", return_value=20000000000):
            assert client.post(path + "/run", json=body).status_code == 409
        with db.pool.connection() as c:
            c.execute("UPDATE external_services SET enabled=false WHERE service='oops'")
        assert client.post(path + "/run", json=body).status_code == 409
        with db.pool.connection() as c:
            c.execute("UPDATE external_services SET enabled=true")
            assert c.execute("SELECT count(*) FROM external_usage").fetchone()["count"] == 0
        execute.assert_not_called()
        assert client.post(path + "/run", json=body).json()["state"] == "failed"
        assert execute.call_args.args[0]["xml"] == preview["content"]
        assert client.post(path + "/run", json=body).status_code == 409
        assert client.get(path).json()["recent"][0]["outcome"]["state"] == "failed"
        assert client.get(base + "/result").json() == original
        monkeypatch.setattr(external, "DAILY_LIMIT", 1)
        ticket = client.post(path + "/preview", json=choice).json()["ticket"]
        assert client.post(path + "/run", json=body | {"ticket": ticket}).status_code == 429
        sign_in(client, db, "bob")
        assert client.get(path).status_code in (403, 404)
        assert client.post(path + "/run", json=body).status_code in (403, 404)
        execute.assert_called_once()

    def test_guest_no_external_calls(self, service):
        client, db, *_ = service
        ws = guest(client)
        from uuid import uuid4

        path = f"/api/workspaces/{ws}/jobs/{uuid4()}/external"
        assert client.get(path).status_code == 403
        assert (
            client.post(path + "/preview", json={"service": "oops", "target": 0}).status_code == 403
        )
