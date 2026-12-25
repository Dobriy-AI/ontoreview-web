"""Downloadable outputs built by the pinned OntoReview library inside a worker."""

import base64
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from .contracts import FORMATS, MAX_RESULT


def add_file(web, name, data):
    if len(data) > MAX_RESULT // 2:
        raise ValueError("File exceeds the download budget")
    web.setdefault("artifacts", []).append(
        {"name": name, "bytes": len(data), "data": base64.b64encode(data).decode()}
    )


def describe(suggestion, session):
    item = suggestion.to_dict()
    item["safe"] = suggestion.safe
    item["yaml"] = not session.is_linkml or session.yaml_writable(suggestion)
    # Bind approval to the exact proposed options, not just the finding's title.
    item["fingerprint"] = sha256(
        json.dumps([item[k] for k in ("id", "fields", "options", "flags")], sort_keys=True).encode()
    ).hexdigest()
    return item


def revised_copy(session, decisions, directory, web):
    from ontoreview.fixes.rules import missing_values

    for decision in decisions:
        suggestion = session.get(decision.id)
        if describe(suggestion, session)["fingerprint"] != decision.fingerprint:
            raise ValueError("Suggestion changed")
        if suggestion.fields:
            if decision.option or decision.values.keys() != {f.name for f in suggestion.fields}:
                raise ValueError("Unexpected fields")
            if missing_values(suggestion, decision.values):
                raise ValueError("Incomplete fields")
            for field in suggestion.fields:
                if field.kind == "choice" and decision.values[field.name] not in dict(
                    field.choices
                ):
                    raise ValueError("Unknown choice")
        elif decision.values or decision.option >= len(suggestion.options):
            raise ValueError("Unexpected option")
        accepted = session.accept(
            decision.id, option=decision.option, values=decision.values, via="review"
        )
        if origin := decision.attribution:
            accepted.suggestion.made_by = {
                "type": "llm",
                "provider": "openai",
                "model": origin.model,
            }
            accepted.edited = origin.edited
    target = directory / ("ontology-v1" + session.source.suffix.lower())
    result = session.write(out=target)
    files = [result.path, result.patch, result.record]
    extra = directory / "ontology-v1.patch.yaml"
    if extra.exists() and extra not in files:
        files.append(extra)
    for path in files:
        add_file(web, path.name, path.read_bytes())
    web["revision"] = {
        "name": result.path.name,
        "applied": result.applied,
        "fixed": result.fixed,
        "new": result.new_findings,
        "converted": result.path.suffix != target.suffix,
    }
    return result.path


def documents(source, cfg, output, directory, web):
    from ontoreview.build import build, build_single_file, export_docs

    # Keep upstream's built-in checks in the docs. The hosted report has the
    # additional evaluators, whose input and time limits are controlled here.
    config = cfg.model_copy(deep=True)
    config.format = FORMATS[source.suffix.lower()]
    ev = config.evaluation
    ev.robot = ev.reasoner = ev.ontocheck = ev.iri_checks = "off"
    if output == "single":
        html = directory / "ontology.html"
        build_single_file(source, out_file=html, config=config)
        add_file(web, html.name, html.read_bytes())
        return
    root = directory / "docs"
    if output == "site":
        build(source, out=root, config=config)
    else:
        export_docs(source, out=root, config=config, myst=output == "myst")
    archive = directory / (output + ".zip")
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root):
                z.write(path, path.relative_to(root))
    add_file(web, archive.name, archive.read_bytes())


def review_outputs(session, options, web):
    from ontoreview.fixes import MissingMetadata
    from ontoreview.fixes.external import external_suggestions
    from ontoreview.report.html import quality_html

    notes = web.setdefault("notes", [])
    try:
        external_suggestions(session, session.report.external)
    except Exception:
        notes.append("Some external findings could not be matched to suggested fixes.")
    suggestions = session.suggestions
    web["suggestions"] = [describe(s, session) for s in suggestions[:1000]]
    web["suggestion_count"] = len(suggestions)
    with TemporaryDirectory(prefix="outputs-") as tmp:
        directory = Path(tmp)
        source = session.source
        if options.fixes:
            try:
                source = revised_copy(session, options.fixes, directory, web)
            except Exception:
                web.pop("artifacts", None)
                notes.append(
                    "No revised copy was saved. Check the selected values and options, then try again."
                )
                return
        if options.build.output != "check":
            try:
                documents(source, session.cfg, options.build.output, directory, web)
            except MissingMetadata as error:
                web["missing"] = error.missing
            except Exception:
                notes.append(
                    "The documentation could not be exported. Try a smaller output or fewer sections."
                )
        try:
            add_file(web, "quality.html", quality_html(session.onto, session.report).encode())
        except Exception:
            notes.append(
                "The standalone quality report could not be exported. The JSON report is available."
            )


def fit_result(result):
    """Keep the original assessment if optional exports would overflow the transfer limit."""
    web = result.get("web", {})
    if len(json.dumps(result)) <= MAX_RESULT:
        return
    notes = web.setdefault("notes", [])
    files = web.get("artifacts", [])
    for names, message in [
        ({"quality.html"}, "The standalone quality report exceeded the download limit."),
        (
            {"site.zip", "myst.zip", "markdown.zip", "ontology.html", "changes.html", "changes.md"},
            "The export exceeded the result limit. Try a smaller file or fewer sections.",
        ),
    ]:
        if any(a["name"] in names for a in files):
            files[:] = [a for a in files if a["name"] not in names]
            notes.append(message)
            if len(json.dumps(result)) <= MAX_RESULT:
                return
    while web.get("suggestions") and len(json.dumps(result)) > MAX_RESULT:
        web["suggestions"] = web["suggestions"][: len(web["suggestions"]) // 2]
    if len(json.dumps(result)) > MAX_RESULT and web.get("revision"):
        web.pop("artifacts", None)
        web.pop("revision")
        notes.append("The revised files exceeded the result limit.")
