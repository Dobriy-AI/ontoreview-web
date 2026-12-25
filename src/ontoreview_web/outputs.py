"""Downloadable outputs built by the pinned OntoReview library inside a worker."""

import base64
import json
import signal
import threading
import time
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from . import publication
from .contracts import FORMATS, MAX_RESULT

# Only spend a small part of an isolated assessment on optional previews.
PREVIEW_SECONDS = 2.0
PREVIEW_BUDGET = 12.0


@contextmanager
def _preview_timeout(seconds):
    # The Linux worker runs one assessment on its main thread. In library use,
    # leave other threads and an existing alarm alone and check elapsed time.
    deadline = time.monotonic() + seconds
    interruptible = (
        threading.current_thread() is threading.main_thread()
        and hasattr(signal, "setitimer")
        and not signal.getitimer(signal.ITIMER_REAL)[0]
    )

    def expired(signum, frame):
        raise TimeoutError

    if interruptible:
        previous = signal.signal(signal.SIGALRM, expired)
    try:
        if interruptible:
            signal.setitimer(signal.ITIMER_REAL, seconds)
        yield
        if time.monotonic() >= deadline:
            raise TimeoutError
    finally:
        if interruptible:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)


def preview_options(session, suggestions):
    """Reuse the original session, including its enabled checks and cached baseline."""
    deadline = time.monotonic() + PREVIEW_BUDGET
    space = MAX_RESULT // 16
    for suggestion in suggestions:
        if not suggestion.options:
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            suggestion.checked = {"unavailable": "budget"}
            continue
        try:
            # precheck([]) would check the entire session. Pass exactly one suggestion.
            with _preview_timeout(min(remaining, PREVIEW_SECONDS)):
                session.precheck([suggestion])
                size = len(json.dumps(suggestion.checked))
            if size > space:
                suggestion.checked = {"unavailable": "size"}
            else:
                space -= size
        except TimeoutError:
            suggestion.checked = {"unavailable": "timeout"}
        except Exception:
            # A failed option must not look like a check with no new findings.
            suggestion.checked = {"unavailable": "error"}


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

    from . import refinements

    available = {item["id"]: item for item in web.get("refinements", [])}
    for decision in decisions:
        if decision.id in available:
            refinements.apply(session, decision, available[decision.id])
            continue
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


def documents(source, cfg, output, directory, web, project=None):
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
        add_file(web, html.name, publication.html_page(html.read_text(encoding="utf-8")).encode())
        return
    root = directory / "docs"
    if output == "site" and project and project.manifest.collection:
        from ontoreview.collection import build_collection, find_ontologies, slugs_for

        files, _ = find_ontologies(project.folder)
        slugs = slugs_for(files, project.folder)
        if len(files) != len(project.manifest.files) - bool(project.questions) or len(
            set(slugs.values())
        ) != len(files):
            web["notes"].append(
                "For a collection, use distinct ontology names and .rdf instead of .xml."
            )
            return
        config.format = None
        result = build_collection(project.folder, out=root, config=config, deploy_files=False)
        if result.failed:
            web["notes"].append(
                "Collection export failed for "
                + ", ".join(e.source for e in result.failed)
                + ". Check metadata requirements and file formats."
            )
            return
        web["collection"] = [
            {"path": e.source, "terms": e.terms, "title": e.title} for e in result.ok
        ]
    elif output == "site":
        build(source, out=root, config=config)
    else:
        export_docs(source, out=root, config=config, myst=output == "myst")
    archive = directory / (output + ".zip")
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root):
                name = path.relative_to(root)
                if path.suffix == ".html" or path.name in {
                    "ontology.json",
                    "quality.md",
                    "llms-full.txt",
                }:
                    z.writestr(str(name), publication.archive_text(path))
                else:
                    z.write(path, name)
    add_file(web, archive.name, archive.read_bytes())


def review_outputs(session, options, web, project=None):
    from ontoreview.fixes import MissingMetadata
    from ontoreview.fixes.external import external_suggestions

    notes = web.setdefault("notes", [])
    try:
        external_suggestions(session, session.report.external)
    except Exception:
        notes.append("Some external findings could not be matched to suggested fixes.")
    suggestions = session.suggestions[:1000]
    # Saving a revised copy already runs the full combined upstream recheck.
    if not options.fixes:
        preview_options(session, suggestions)
    web["suggestions"] = [describe(s, session) for s in suggestions]
    web["suggestion_count"] = len(session.suggestions)
    from . import refinements

    web["refinements"] = refinements.candidates(session)
    with TemporaryDirectory(prefix="outputs-") as tmp:
        directory = Path(tmp)
        source = session.source
        if options.fixes:
            try:
                source = revised_copy(session, options.fixes, directory, web)
                if project:
                    # Only the disposable workspace changes. Preserve all imports, aliases and questions.
                    project.root.write_bytes(source.read_bytes())
                    source = project.root
                    snapshot = project.manifest.model_copy(deep=True)
                    for member in snapshot.files:
                        if member.path == snapshot.root:
                            member.size = source.stat().st_size
                    archive = directory / "ontology-v1.zip"
                    snapshot.write(
                        archive,
                        lambda m: (
                            project.questions
                            if m.path == snapshot.questions
                            else project.folder / m.path
                        ).read_bytes(),
                    )
                    add_file(web, archive.name, archive.read_bytes())
                    web["revision"]["name"] = archive.name
            except Exception:
                web.pop("artifacts", None)
                web.pop("revision", None)
                notes.append(
                    "No revised copy was saved. Check the selected values and options, then try again."
                )
                return
        if options.build.output != "check":
            try:
                documents(source, session.cfg, options.build.output, directory, web, project)
            except MissingMetadata as error:
                web["missing"] = error.missing
            except Exception:
                notes.append(
                    "The documentation could not be exported. Try a smaller output or fewer sections."
                )
        try:
            add_file(
                web, "quality.html", publication.standalone_report(session.onto, session.report)
            )
        except Exception:
            notes.append(
                "The standalone quality report could not be exported. The JSON report is available."
            )


def fit_result(result):
    """Keep the original assessment if optional exports would overflow the transfer limit."""
    web = result.get("web", {})
    size = len(json.dumps(result))
    if size <= MAX_RESULT:
        return
    if web.pop("external_inputs", None):
        size = len(json.dumps(result))
        if size <= MAX_RESULT:
            return
    if web.pop("refinements", None):
        size = len(json.dumps(result))
        if size <= MAX_RESULT:
            return
    # Drop optional previews before sacrificing an export or a reviewable suggestion.
    for item in reversed(web.get("suggestions", [])):
        checked = item.get("checked", {})
        if checked.get("options"):
            item["checked"] = {"unavailable": "size"}
            size -= len(json.dumps(checked)) - len(json.dumps(item["checked"]))
            if size <= MAX_RESULT:
                return
    # Even small status markers can put a nearly full report over the limit.
    for item in web.get("suggestions", []):
        if item.get("checked", {}).get("unavailable"):
            item["checked"] = {}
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
