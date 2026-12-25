"""Parity with local imports, safe project snapshots and bounded question files."""

import io
import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from zipfile import ZipFile

import pytest
from ontoreview.build import build, load_competency_questions
from ontoreview.config import Config
from ontoreview.fixes import FixSession
from pydantic import ValidationError
from test_service import personal, sign_in
from test_service import service as service
from test_toolkit import LOCAL, decision, files
from test_worker import payload

from ontoreview_web.engine import assess
from ontoreview_web.options import BuildOptions, JobOptions
from ontoreview_web.project_loader import check_questions
from ontoreview_web.projects import MAX_INPUT, Manifest, ProjectError, store_project
from ontoreview_web.worker import execute, stage

FIXTURES = Path(__file__).parent / "fixtures"
ROOT = (FIXTURES / "project-root.ttl").read_bytes()
MEDIA = (FIXTURES / "project-media.ttl").read_bytes()
QUESTIONS = (FIXTURES / "project-questions.yaml").read_bytes()
IRI = "https://example.org/media"
DATA = {"books/root.ttl": ROOT, "media.ttl": MEDIA, "checks.yaml": QUESTIONS}


def upload_bytes(inputs=DATA, aliases=None, collection=False):
    manifest = dict(
        root=next(iter(inputs)),
        files=[
            dict(path=path, size=len(data), iri=(aliases or {}).get(path, ""))
            for path, data in inputs.items()
        ],
        questions="checks.yaml" if "checks.yaml" in inputs else "",
        collection=collection,
    )
    return json.dumps(manifest).encode() + b"\n" + b"".join(inputs.values())


def package(tmp_path, *args, **kwargs):
    file = io.BytesIO(upload_bytes(*args, **kwargs))
    size, digest = store_project(file, MAX_INPUT)
    data = file.read()
    assert len(data) == size and sha256(data).hexdigest() == digest
    path = tmp_path / "library.zip"
    path.write_bytes(data)
    return path


def test_local_parity_and_revised_project(tmp_path, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("An offline project attempted an external request")

    monkeypatch.setattr("socket.getaddrinfo", no_network)
    monkeypatch.setattr("rdflib.parser._urlopen", no_network)
    monkeypatch.setattr("urllib.request.urlopen", no_network)
    source = package(tmp_path)
    original = source.read_bytes()
    options = JobOptions(
        build=LOCAL | dict(output="site", require_metadata=False, additional_languages=["de"])
    )
    task = payload(original) | {"suffix": ".zip", "options": options.model_dump()}
    stage(task, tmp_path)
    execute(tmp_path)
    result = json.loads((tmp_path / "result.json").read_bytes())
    web = result["web"]
    assert result["source"]["sha256"] == sha256(original).hexdigest()
    assert web["project"]["root_sha256"] == sha256(ROOT).hexdigest()
    assert web["project"]["imports"] == [{"path": "media.ttl", "iri": IRI}]
    assert [q["status"] for q in web["questions"]] == ["passed", "passed"]
    assert web["questions"][1]["total"] == 2
    # Compare against a separately constructed upstream session, without the web adapter.
    config = Config(
        load_imports=True,
        include_imported=True,
        imports={IRI: str(FIXTURES / "project-media.ttl")},
        languages=["en", "de"],
        require_metadata=False,
        plugins=[],
        ai={"enabled": False},
        competency_questions=[str(FIXTURES / "project-questions.yaml")],
        evaluation={
            "robot": "off",
            "reasoner": "off",
            "ontocheck": "off",
            "iri_checks": "off",
            "oops": "off",
            "si": "off",
            "cdi": "off",
            "reuse_online": False,
            "reuse_wikidata": False,
        },
    )
    offline = FixSession(FIXTURES / "project-root.ttl", config=config)
    load_competency_questions(config, offline.loaded, offline.onto, offline.report)
    assert {t["iri"] for t in web["terms"]} == set(offline.onto.terms)
    assert result["summary"]["raw_findings"] == len(offline.report.findings)
    assert result["issues"] == json.loads(json.dumps(offline.report.merged_issues()))
    out = tmp_path / "offline"
    build(offline.source, out=out, config=config, deploy_files=False)
    with ZipFile(io.BytesIO(files(web)["site.zip"])) as archive:
        for location, word in [("index.html", b"Book"), ("de/index.html", b"Buch")]:
            assert word in archive.read(location) and word in (out / location).read_bytes()
        for name in ("competency-questions.json", "ontology.json"):
            actual = json.loads(archive.read(name))
            expected = json.loads((out / name).read_bytes())
            if name == "ontology.json":
                # Different run time and source directory. Verify the input digest separately.
                for info in (actual, expected):
                    info.pop("provenance")
            assert actual == expected

    title = next(s for s in web["suggestions"] if s["rule"] == "OR001")
    updated = assess(
        source, JobOptions(build=LOCAL, fixes=[decision(title, {"title": "Local library"})])
    )["web"]
    assert updated["revision"]["name"] == "ontology-v1.zip"
    new = tmp_path / "new.zip"
    new.write_bytes(files(updated)["ontology-v1.zip"])
    with ZipFile(new) as z:
        assert z.read("media.ttl") == MEDIA and z.read("checks.yaml") == QUESTIONS
    checked = assess(new, JobOptions(build=LOCAL))
    assert checked["ontology"]["title"] == "Local library"
    assert checked["web"]["questions"][1]["total"] == 2
    assert source.read_bytes() == original


def test_collection_and_alias(tmp_path):
    source = package(
        tmp_path,
        {
            "root.ttl": ROOT,
            "alias.ttl": MEDIA.replace(b"media>", b"other>"),
            "checks.yaml": QUESTIONS,
        },
        aliases={"alias.ttl": IRI},
        collection=True,
    )
    web = assess(
        source,
        JobOptions(
            build=LOCAL | dict(output="site", require_metadata=False, additional_languages=["de"])
        ),
    )["web"]
    assert len(web["collection"]) == 2 and web["project"]["imports"][0]["path"] == "alias.ttl"
    with ZipFile(io.BytesIO(files(web)["site.zip"])) as z:
        for path in [
            "index.html",
            "alias/index.html",
            "root/de/index.html",
            "root/competency-questions.json",
        ]:
            assert z.read(path)


def test_relative_transitive_and_cyclic_imports(tmp_path):
    root = ROOT.replace(IRI.encode(), b"../media.ttl", 1)
    sub = MEDIA + b"\n<https://example.org/media> owl:imports <nested.ttl> ."
    nested = b"@prefix owl: <http://www.w3.org/2002/07/owl#> . <https://example.org/third> a owl:Ontology ; owl:imports <https://example.org/books> ."
    source = package(tmp_path, {"books/root.ttl": root, "media.ttl": sub, "nested.ttl": nested})
    web = assess(source, JobOptions(build=LOCAL))["web"]
    assert sorted(i["path"] for i in web["project"]["imports"]) == [
        "books/root.ttl",
        "media.ttl",
        "nested.ttl",
    ]


@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        ({"root.ttl": ROOT}, "Missing import"),
        ({"root.ttl": ROOT, "base.ttl": MEDIA, "duplicate.ttl": MEDIA}, "Ambiguous import"),
        (
            {
                "root.ttl": ROOT,
                "base.ttl": MEDIA + b"\n<urn:a> owl:imports <file:///outside.ttl> .",
            },
            "Missing import",
        ),
        ({"root.ttl": ROOT, "base.ttl": b"invalid"}, "Could not parse"),
    ],
)
def test_unresolved_project_never_starts_review(tmp_path, inputs, message, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("No incomplete import map may reach upstream import resolution")

    monkeypatch.setattr(import_module("ontoreview.build"), "load_ontology", unexpected)
    with pytest.raises(ProjectError, match=message):
        assess(package(tmp_path, inputs), JobOptions(build=LOCAL))


@pytest.mark.parametrize(
    "name",
    [
        "../dep.ttl",
        "x/../../a.ttl",
        "/absolute.ttl",
        "a\\b.ttl",
        "other//dep.ttl",
        "C:/a.ttl",
        "a%2fb.ttl",
        ".hidden.ttl",
        "catalog-v001.xml",
        "root.TTL",
    ],
)
def test_manifest_rejects_unsafe_paths(name, tmp_path):
    with pytest.raises(ProjectError):
        package(tmp_path, {"root.ttl": ROOT, name: MEDIA})


def test_project_limits(tmp_path):
    with pytest.raises(ProjectError):
        package(tmp_path, {f"{n}.ttl": MEDIA for n in range(21)})
    with pytest.raises(ProjectError):
        package(tmp_path, {"a.ttl": ROOT, "b.ttl": MEDIA}, aliases={"a.ttl": IRI, "b.ttl": IRI})
    with pytest.raises(ProjectError):
        Manifest.parse(
            json.dumps(
                dict(root="a.ttl", files=[dict(path=x, size=MAX_INPUT) for x in ["a.ttl", "b.ttl"]])
            )
        )
    for data in [upload_bytes()[:-1], upload_bytes() + b"x"]:
        with pytest.raises(ProjectError):
            store_project(io.BytesIO(data), MAX_INPUT)
    for extra in [["en"], ["../"], ["es", "fr", "it", "de", "pt"]]:
        with pytest.raises(ValidationError):
            BuildOptions(additional_languages=extra)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM <https://example.org/data> WHERE { ?s ?p ?o }",
        "ASK { { SELECT * WHERE { SERVICE <https://example.org/sparql> { ?s ?p ?o } } } }",
        "INSERT DATA { <urn:a> <urn:b> <urn:c> }",
    ],
)
def test_local_questions_only(tmp_path, query):
    path = tmp_path / "check.yaml"
    path.write_text(json.dumps({"questions": [{"question": "Example?", "sparql": query}]}))
    with pytest.raises(ProjectError):
        check_questions(path)
    path.write_text("example_data: [/etc/hosts]\nquestions: [Example]")
    with pytest.raises(ProjectError, match="example data"):
        check_questions(path)


@pytest.mark.integration
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_api_accepts_only_explicit_projects(service):
    client, db, objects, _, _ = service
    sign_in(client, db)
    workspace = personal(client)
    url = f"/api/workspaces/{workspace}/jobs?filename=library.zip"
    assert client.post(url, content=upload_bytes()).status_code == 415
    headers = {"x-ontoreview-project": "1"}
    assert (
        client.post(url, headers=headers, content=upload_bytes({"../x.ttl": MEDIA})).status_code
        == 422
    )
    reply = client.post(url, headers=headers, content=upload_bytes())
    assert reply.status_code == 201
    job = db.claim()
    data = objects.data[job["source_key"]]
    assert sha256(data).hexdigest() == reply.json()["source_sha256"]
    with ZipFile(io.BytesIO(data)) as archive:
        assert archive.read("media.ttl") == MEDIA
        assert archive.read("books/root.ttl") == ROOT
