"""Keep the pinned engine's documentation portable outside its build directory.

OntoReview 1.0.13 shares templates between multi-file sites and standalone reports.
Adapt only the affected generated links, leaving the engine and source data untouched.
"""

import base64
import json
import re
from html import escape
from pathlib import Path


def html_page(page: str) -> str:
    # The template emits links even when built-in checks are the only evaluator.
    if 'href="#quality-builtin"' in page and 'id="quality-builtin"' not in page:
        finding = '<details class="finding '
        page = page.replace(
            finding, '<h3 class="subhead" id="quality-builtin">OntoReview</h3>\n' + finding, 1
        )
    return page.replace("<p>1 checks ran on this version", "<p>1 check ran on this version", 1)


def archive_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        if path.name == "graph.html":
            # The interactive graph has no Markdown counterpart in this engine.
            text = re.sub(
                r'<link rel="alternate" type="text/markdown" href="(?:\.\./)*graph\.md" title="Markdown">',
                "",
                text,
                count=1,
            )
        return html_page(text)

    if path.name == "ontology.json":
        data = json.loads(text)
        source = (data.get("provenance") or {}).get("source")
        if source and source.get("name"):
            source["location"] = source["name"]
            return json.dumps(data, ensure_ascii=False, indent=1)
    if path.name in {"quality.md", "llms-full.txt"}:
        # Both Markdown and MyST already define the containing quality section.
        if '<a id="quality-builtin">' not in text and "(quality-builtin)=" not in text:
            text = text.replace("[OntoReview](#quality-builtin)", "[OntoReview](#quality)")
        return text.replace("\n1 checks ran on this version", "\n1 check ran on this version", 1)
    return text


def standalone_report(onto, report) -> bytes:
    from ontoreview.report.html import quality_html
    from ontoreview.report.models import TOOLS

    page = html_page(quality_html(onto, report))
    # The report template uses .content, outside the site's normal .main layout.
    # Keep narrow screens usable even for the full metrics and releases tables.
    style = """
main.content {max-width:74rem; min-height:100vh; padding:0 clamp(1rem,4vw,3rem) 3rem;
              background:var(--paper); overflow-wrap:anywhere}
main.content .plain {display:block; overflow-x:auto}
main.content dd {margin:0 0 1rem}
main.content dt:target {background:var(--rule)}
@media print {main.content .plain {display:table; overflow:visible}}
"""
    page = page.replace("</style>", style + "</style>", 1)

    # A standalone report has no term pages. Give referenced terms an in-page
    # destination with the full, unambiguous IRI, even for an unpublished input.
    targets = set(re.findall(r'<a href="#([^"]+)"', page))
    targets.difference_update(re.findall(r' id="([^"]+)"', page))
    entries = []
    for term in onto.terms.values():
        anchor = escape(term.anchor)
        if anchor in targets:
            targets.remove(anchor)
            entries.append(
                f'<dt id="{anchor}"><b>{escape(term.label)}</b></dt>'
                f"<dd><code>{escape(term.iri)}</code></dd>"
            )
    if entries:
        section = '<section class="section"><h2>Referenced terms</h2><dl>'
        page = page.replace("</main>", section + "".join(entries) + "</dl></section></main>", 1)

    # Match upstream build.write_records, but keep the frozen records downloadable
    # from a single HTML file without a server or a sibling directory.
    for key, name in (("iri", "iri-checks.json"), ("cdi", "cdi.json"), ("si", "si.json")):
        link = f'href="{name}"'
        if link not in page:
            continue
        for check in report.external:
            if check.tool == TOOLS[key].name and check.provenance:
                raw = json.dumps(check.provenance, ensure_ascii=False).encode()
                encoded = base64.b64encode(raw).decode()
                page = page.replace(
                    link, f'download="{name}" href="data:application/json;base64,{encoded}"'
                )
                break
    return page.encode()
