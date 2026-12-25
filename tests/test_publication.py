"""Verify the generated files as a reader would receive them."""

import base64
import io
import json
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from zipfile import ZipFile

import pytest

from ontoreview_web.engine import assess
from ontoreview_web.options import JobOptions

SOURCE = Path(__file__).parent / "fixtures" / "example.ttl"


class Page(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.ids = set()
        self.urls = []
        self.downloads = {}
        self.feed(data.decode())

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "id" in values:
            self.ids.add(values["id"])
        for attr in ("href", "src"):
            if url := values.get(attr):
                self.urls.append(url)
                if values.get("download") and url.startswith("data:application/json;base64,"):
                    self.downloads[values["download"]] = json.loads(
                        base64.b64decode(url.split(",", 1)[1], validate=True)
                    )


def check_links(files):
    pages = {name: Page(data) for name, data in files.items() if name.endswith(".html")}
    for name, page in pages.items():
        for ref in page.urls:
            url = urlsplit(urljoin("https://example.invalid/docs/" + name, ref))
            if url.hostname != "example.invalid":
                continue
            assert url.path.startswith("/docs/")
            target = unquote(url.path[6:])
            assert target in files, (name, ref)
            if url.fragment:
                assert unquote(url.fragment) in pages[target].ids, (name, ref)
    return pages


def build(output, source=SOURCE, **kwargs):
    options = dict(
        output=output,
        robot=False,
        reasoner="off",
        iri_checks=False,
        ontocheck=False,
        require_metadata=False,
    )
    web = assess(source, JobOptions(build=options | kwargs))["web"]
    assert not web["notes"]
    return {f["name"]: base64.b64decode(f["data"]) for f in web["artifacts"]}


@pytest.mark.parametrize("layout", ["single", "multi"])
def test_site_under_a_subdirectory(layout):
    outputs = build("site", layout=layout, additional_languages=["de"])
    with ZipFile(io.BytesIO(outputs["site.zip"])) as archive:
        files = {path: archive.read(path) for path in archive.namelist()}
    pages = check_links(files)
    assert {"index.html", "de/index.html", "standalone.html"} <= pages.keys()
    if layout == "multi":
        assert {"graph.html", "de/graph.html", "quality.html", "de/quality.html"} <= pages.keys()
    assert "quality-builtin" in pages["standalone.html"].ids
    assert json.loads(files["ontology.json"])["provenance"]["source"]["location"] == SOURCE.name
    for name in ["quality.md", "llms-full.txt"]:
        assert b"[OntoReview](#quality)" in files[name]


@pytest.mark.parametrize("output", ["markdown", "myst"])
def test_quality_markdown_links_to_its_section(output):
    with ZipFile(io.BytesIO(build(output)[output + ".zip"])) as archive:
        report = archive.read("quality.md")
        assert b"[OntoReview](#quality)" in report
        assert b"#quality-builtin" not in report
        assert (b"(quality)=" if output == "myst" else b'<a id="quality">') in report


def test_independent_single_html_and_quality_downloads():
    for name, data in build("single").items():
        page = check_links({name: data})[name]
        assert "quality-builtin" in page.ids
        assert "Document" in page.ids


def test_report_includes_the_iri_record():
    report = build("check", source=SOURCE.with_name("drafts.ttl"), iri_checks=True)["quality.html"]
    page = check_links({"quality.html": report})["quality.html"]
    assert page.downloads["iri-checks.json"]["releases"]
    assert page.downloads["iri-checks.json"]["database"] is None
