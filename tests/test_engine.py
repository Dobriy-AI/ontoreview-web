"""Exercise the actual pinned engine. Network access is disabled by pytest-socket."""

import json
from hashlib import sha256
from pathlib import Path

import pytest

from ontoreview_web.engine import assess

FIXTURE = Path(__file__).parent / "fixtures" / "example.ttl"


def test_upstream_result_contract_and_findings():
    original = FIXTURE.read_bytes()
    result = assess(FIXTURE)
    assert result["schema"] == "ontoreview.evaluation/1"
    assert result["source"]["sha256"] == sha256(original).hexdigest()
    assert result["source"]["location"] == "example.ttl"
    assert result["evaluations"]["rules"]["status"] == "ran"
    assert all(
        value["status"] == "off" for name, value in result["evaluations"].items() if name != "rules"
    )
    assert result["issues"]
    assert result["report"]["findings"]
    assert any(finding["rule"] == "OB010" for finding in result["report"]["findings"])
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
    assert assess(source)["evaluations"]["rules"]["status"] == "ran"


def test_imports_are_not_followed(tmp_path):
    source = tmp_path / "example.ttl"
    source.write_text(
        FIXTURE.read_text() + "\nex: owl:imports <https://example.invalid/not-fetched.owl> .\n"
    )
    assert assess(source)["evaluations"]["rules"]["status"] == "ran"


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
