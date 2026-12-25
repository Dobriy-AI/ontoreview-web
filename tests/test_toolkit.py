"""Hosted workflows exercised against the real, network-disabled upstream engine."""

import base64
import io
import json
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest
from pydantic import ValidationError

from ontoreview_web.engine import assess
from ontoreview_web.options import Alignment, BuildOptions, JobOptions, rule_catalog
from ontoreview_web.presentation import upstream_presentation

FIXTURE = Path(__file__).parent / "fixtures" / "example.ttl"
LOCAL = {"robot": False, "reasoner": "off", "iri_checks": False, "ontocheck": False}


def run(source=FIXTURE, fixes=None, **options):
    return assess(source, JobOptions(build=LOCAL | options, fixes=fixes or []))


def files(web):
    return {
        entry["name"]: base64.b64decode(entry["data"], validate=True)
        for entry in web.get("artifacts", [])
    }


def test_upstream_formats_and_controls_are_accounted_for():
    choices = {row[0] for row in upstream_presentation()["FORMATS"]}
    assert choices == {"site", "markdown", "myst", "single", "check", "diff", "interop"}
    for output in choices - {"diff", "interop"}:
        assert BuildOptions(output=output).output == output
    assert "OR010" in rule_catalog()
    for setting in (
        {"rules": {"made-up": "off"}},
        {"language": "../path"},
        {"ui": {"accent": "red"}},
        {"robot": "on"},
        {"output": "raw"},
        {"load_imports": True},
        {"plugins": ["demo"]},
        {"ai": {"enabled": True}},
    ):
        with pytest.raises(ValidationError):
            BuildOptions(**setting)
    with pytest.raises(ValidationError):
        Alignment(k_max=100)


@pytest.mark.parametrize("output", ["site", "single", "markdown", "myst"])
def test_build_upstream_documentation(output):
    result = run(
        output=output,
        require_metadata=False,
        layout="multi",
        ui={"font": "sans", "graph_notation": "uml", "accent": "#3366cc"},
        rules={"OR001": "off", "OR010": "info"},
    )
    assert result["web"]["notes"] == []
    assert result["evaluations"]["robot"]["status"] == "off"
    assert result["evaluations"]["reasoner"]["status"] == "off"
    assert result["evaluations"]["iri"]["status"] == "off"
    checks = {f["rule"]: f["severity"] for f in result["report"]["findings"]}
    assert "OR001" not in checks
    assert checks["OR010"] == "info"
    data = files(result["web"])
    assert b"Quality report" in data["quality.html"]
    if output == "single":
        assert b"Document" in data["ontology.html"]
    else:
        with ZipFile(io.BytesIO(data[output + ".zip"])) as archive:
            names = archive.namelist()
            assert "quality.json" in names
            assert not any(n.startswith("/") or ".." in n.split("/") for n in names)
            assert any(n.endswith(".html" if output == "site" else ".md") for n in names)
            if output == "myst":
                assert "conf.py" in names


def decision(s, fields):
    return {key: s[key] for key in ("id", "fingerprint")} | {
        "values": {f["name"]: fields[f["name"]] for f in s["fields"]}
    }


def test_metadata_gate_fix_patch_and_documentation_use_a_copy():
    original = FIXTURE.read_bytes()
    web = run(output="single")["web"]
    assert set(web["missing"]) == {"title", "creators", "description", "license"}
    assert "ontology.html" not in files(web)
    fields = {
        "title": "Test catalog",
        "creators": "A. Tester",
        "description": "Example catalog.",
        "license": "https://creativecommons.org/licenses/by/4.0/",
    }
    decisions = [decision(s, fields) for s in web["suggestions"] if s["required"] or s["safe"]]
    result = run(output="single", fixes=decisions)
    web = result["web"]
    assert web["revision"]["applied"] == len(decisions)
    assert web["revision"]["fixed"]
    assert web["revision"]["new"] == []
    outputs = files(web)
    assert b"Test catalog" in outputs["ontology.html"]
    assert b"Test catalog" in outputs["ontology-v1.ttl"]
    assert b"INSERT" in outputs["ontology-v1.patch.ru"]
    record = json.loads(outputs["ontology-v1.fixes.json"])
    assert record["source"]["sha256"] == result["source"]["sha256"] == sha256(original).hexdigest()
    assert record["output"]["sha256"] == sha256(outputs["ontology-v1.ttl"]).hexdigest()
    assert FIXTURE.read_bytes() == original
    decisions[-1]["fingerprint"] = "0" * 64
    stale = run(fixes=decisions)["web"]
    assert stale["notes"] and "revision" not in stale and not files(stale)


@pytest.mark.parametrize(
    ("suffix", "content"),
    [
        (
            ".yaml",
            "id: https://example.org/demo/\nname: demo\nimports: [linkml:types]\nclasses:\n  Document: {}\n",
        ),
        (
            ".jsonld",
            '{"@context":{"owl":"http://www.w3.org/2002/07/owl#"},"@id":"https://example.org/demo/Document","@type":"owl:Class"}',
        ),
        (
            ".nt",
            "<https://example.org/demo/Document> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <http://www.w3.org/2002/07/owl#Class> .\n",
        ),
        (".n3", FIXTURE.read_text()),
    ],
)
def test_local_formats(tmp_path, suffix, content):
    source = tmp_path / ("input" + suffix)
    source.write_text(content)
    result = run(source)
    assert any("Document" in t["iri"] for t in result["web"]["terms"])
    assert result["source"]["sha256"] == sha256(source.read_bytes()).hexdigest()
    if suffix == ".yaml":
        title = next(s for s in result["web"]["suggestions"] if s["rule"] == "OR002")
        fixed = run(source, fixes=[decision(title, {"description": "My schema"})])
        assert b"My schema" in files(fixed["web"])["ontology-v1.yaml"]


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("input.yml", "id: https://example.org/\nname: demo\nclasses: {}\nimports: [other.yaml]\n"),
        ("input.jsonld", '{"@context":[{"nested":{"@context":"file:other.json"}}]}'),
        ("input.jsonld", '{"@context":{"@import":"https://example.org/other"}}'),
    ],
)
def test_reject_out_of_scope_dependencies(tmp_path, name, content):
    source = tmp_path / name
    source.write_text(content)
    with pytest.raises(ValueError):
        run(source)


def test_elk_reasoning():
    result = run(reasoner="elk")
    assert result["evaluations"]["reasoner"]["status"] == "ran"
    assert "ELK" in result["evaluations"]["reasoner"]["scope"]
    assert result["evaluations"]["robot"]["status"] == "off"


def test_export_budget_prefers_revised_copy_and_keeps_source_report(monkeypatch):
    from ontoreview_web import outputs

    monkeypatch.setattr(outputs, "MAX_RESULT", 2000)
    web = {"revision": {"applied": 1}, "suggestions": []}
    outputs.add_file(web, "ontology-v1.ttl", b"x" * 800)
    outputs.add_file(web, "site.zip", b"x" * 800)
    outputs.add_file(web, "quality.html", b"x" * 800)
    result = {"web": web, "issues": ["original issue"]}
    outputs.fit_result(result)
    assert set(files(web)) == {"ontology-v1.ttl"}
    assert web["revision"]["applied"] == 1
    assert len(web["notes"]) == 2 and len(json.dumps(result)) <= 2000
    assert result["issues"] == ["original issue"]
