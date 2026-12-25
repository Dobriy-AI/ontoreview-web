"""Exercise the actual pinned engine. Network access is disabled by pytest-socket."""

import json
from hashlib import sha256
from pathlib import Path

import pytest

from ontoreview_web.engine import assess

FIXTURE = Path(__file__).parent / "fixtures" / "example.ttl"


def test_upstream_result_contract_and_findings(tmp_path, monkeypatch):
    shared_cache = tmp_path / "shared.sqlite3"
    monkeypatch.setenv("ONTOREVIEW_IRI_DB", str(shared_cache))
    original = FIXTURE.read_bytes()
    result = assess(FIXTURE)
    assert not shared_cache.exists()
    evaluation = result["settings"]["evaluation"]
    assert evaluation["reuse_online"] is False
    assert evaluation["reuse_wikidata"] is False
    assert result["schema"] == "ontoreview.evaluation/1"
    assert result["source"]["sha256"] == sha256(original).hexdigest()
    assert result["source"]["location"] == "example.ttl"
    assert result["evaluations"]["rules"]["status"] == "ran"
    for name in ("rules", "iri", "ontocheck", "robot", "reasoner"):
        assert result["evaluations"][name]["status"] == "ran", result["evaluations"][name]
    for name in ("oops", "cdi", "si"):
        assert result["evaluations"][name]["status"] == "off"
        assert result["evaluations"][name]["reason"]
    assert result["summary"]["consistent"] is True
    external = {r["tool"]: r for r in result["report"]["external"]}
    assert len(external["OntoCheck"]["metrics"]) == 17
    assert {m["metric"] for m in external["OntoCheck"]["metrics"] if m["status"] == "skipped"} == {
        "sparqlEndpoint",
        "rdfDump",
        "searchClass",
    }
    assert external["IRI checks"]["provenance"]["database"] is None
    assert not result["summary"]["failed"]
    assert result["issues"]
    assert result["report"]["findings"]
    findings = result["report"]["findings"]
    assert any(f["rule"] == "OR010" for f in findings)
    assert any(f["rule"] == "OR029" and "foaf:Document" in f["message"] for f in findings)
    assert result["summary"]["raw_findings"] > 0
    assert {term["iri"] for term in result["web"]["terms"]} == {
        "https://example.org/ontology/Document",
        "https://example.org/ontology/Report",
    }
    assert str(FIXTURE.parent.resolve()) not in json.dumps(result)
    assert FIXTURE.read_bytes() == original


def test_adjacent_configuration_is_not_loaded(tmp_path, monkeypatch):
    source = tmp_path / "example.ttl"
    source.write_bytes(FIXTURE.read_bytes())
    (tmp_path / "ontoreview.toml").write_text('plugins = ["must_not_be_loaded:plugin"]\n')
    monkeypatch.chdir(tmp_path)
    result = assess(source)
    assert result["evaluations"]["rules"]["status"] == "ran"


def test_imports_are_not_followed(tmp_path):
    source = tmp_path / "example.ttl"
    source.write_text(
        FIXTURE.read_text() + "\nex: owl:imports <https://example.invalid/not-fetched.owl> .\n"
    )
    result = assess(source)
    for name in ("rules", "robot", "reasoner"):
        assert result["evaluations"][name]["status"] == "ran"
    assert result["summary"]["consistent"] is True


def test_real_reasoner_detects_inconsistency(tmp_path):
    source = tmp_path / "inconsistent.ttl"
    source.write_text(
        FIXTURE.read_text() + "\nex:Document owl:disjointWith ex:Report .\n"
        "ex:item a ex:Document, ex:Report .\n"
    )
    result = assess(source)
    assert result["evaluations"]["reasoner"]["status"] == "ran"
    assert result["summary"]["consistent"] is False
    assert any("inconsistent" in i["key"] for i in result["issues"])


def test_missing_robot_is_an_explicit_failure_without_losing_other_checks(monkeypatch):
    monkeypatch.setattr("ontoreview_web.engine.shutil.which", lambda _: None)
    result = assess(FIXTURE)
    for name in ("robot", "reasoner"):
        assert result["evaluations"][name]["status"] == "error"
        assert "unavailable" in result["evaluations"][name]["error"]
    for name in ("rules", "iri", "ontocheck"):
        assert result["evaluations"][name]["status"] == "ran"


def test_malformed_input_is_an_error(tmp_path):
    source = tmp_path / "broken.ttl"
    source.write_text("This is not Turtle.")
    from rdflib.plugins.parsers.notation3 import BadSyntax

    with pytest.raises(BadSyntax):
        assess(source)


def test_unsupported_input_is_rejected(tmp_path):
    source = tmp_path / "ontology.jsonld"
    source.write_text("{}")
    with pytest.raises(ValueError, match="local"):
        assess(source)
