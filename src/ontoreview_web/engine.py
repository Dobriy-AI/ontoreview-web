"""Offline assessment contract, for trusted local fixtures and isolated workers.

This module is not a sandbox or a public upload endpoint. The service must run
untrusted input in a disposable worker with filesystem and network restrictions.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import entry_points
from pathlib import Path

from .contracts import FORMATS as INPUT_FORMATS
from .contracts import SCHEMAS, unpack_inputs
from .options import Alignment, JobOptions
from .outputs import add_file, fit_result, review_outputs

RESULT_SCHEMA = "ontoreview.evaluation/1"


@contextmanager
def temporary_terms():
    # Upstream OR029's fixer constructs its own Config. A worker runs exactly
    # one job, so point that fallback at the same isolated database too.
    previous = os.environ.get("ONTOREVIEW_IRI_DB")
    with tempfile.TemporaryDirectory(prefix="iri-") as directory:
        try:
            path = str(Path(directory) / "terms.sqlite3")
            os.environ["ONTOREVIEW_IRI_DB"] = path
            yield path
        finally:
            if previous is None:
                os.environ.pop("ONTOREVIEW_IRI_DB", None)
            else:
                os.environ["ONTOREVIEW_IRI_DB"] = previous


def validate_local(source):
    """Do not resolve file references or remote JSON-LD contexts in an upload."""
    suffix = source.suffix.lower()
    if suffix in (".yaml", ".yml"):
        import yaml
        from ontoreview.linkml import is_linkml_file

        schema = yaml.safe_load(source.read_text("utf-8"))
        if not isinstance(schema, dict) or not is_linkml_file(source):
            raise ValueError("Expected a LinkML schema")
        imports = schema.get("imports") or []
        if not isinstance(imports, list):
            imports = [imports]
        if any(not isinstance(imp, str) or not imp.startswith("linkml:") for imp in imports):
            raise ValueError("Use a self-contained LinkML schema")
    elif suffix == ".jsonld":

        def check(value, context=False):
            if isinstance(value, list):
                for child in value:
                    check(child, context)
            elif isinstance(value, dict):
                for key, child in value.items():
                    if key == "@import":
                        raise ValueError("JSON-LD imports are unavailable")
                    check(child, key == "@context")
            elif context and value is not None:
                raise ValueError("Use an inline JSON-LD context")

        check(json.loads(source.read_text("utf-8")))


def assess(source: Path, options: JobOptions | None = None) -> dict:
    if source.suffix.lower() == ".zip":
        from zipfile import BadZipFile

        from .project_loader import local_project

        try:
            with local_project(source.resolve()) as project:
                result = _assess(project.root, options, project)
                result["source"].update(
                    sha256=sha256(source.read_bytes()).hexdigest(),
                    name=source.name,
                    location=source.name,
                )
                fit_result(result)
                return result
        except BadZipFile:
            raise ValueError("Invalid local project snapshot") from None
    return _assess(source, options)


def _assess(source, options, project=None):
    """Run a bounded upstream review with no configuration discovery or network imports."""
    options = options or JobOptions()
    preferences = options.build
    source = source.resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in INPUT_FORMATS:
        raise ValueError("Expected a local RDF or LinkML file")
    if entry_points(group="ontoreview.plugins"):
        raise RuntimeError("The worker environment must not contain OntoReview plugins")

    # Set before importing the engine, and do not inherit an opt-in setting.
    os.environ["DO_NOT_TRACK"] = "1"
    os.environ["ONTOREVIEW_TELEMETRY"] = "off"

    from ontoreview.cli_evaluate import result_dict
    from ontoreview.config import Config
    from ontoreview.fixes import FixSession
    from ontoreview.quality_checks.iri import check_iris
    from ontoreview.quality_checks.logical_consistency import run_reasoner
    from ontoreview.quality_checks.ontocheck import check_ontocheck
    from ontoreview.quality_checks.robot import run_robot
    from ontoreview.report.models import new_report
    from rdflib import Graph
    from rdflib.namespace import OWL

    validate_local(source)
    config = Config(
        **preferences.model_dump(
            include={
                "layout",
                "require_metadata",
                "include_individuals",
                "include_external",
                "include_annotation_properties",
                "include_used_annotation_properties",
                "standalone",
                "llm",
                "sections",
                "ui",
            }
        ),
        checks={
            "disable": [key for key, v in preferences.rules.items() if v == "off"],
            "severity": {key: v for key, v in preferences.rules.items() if v != "off"},
        },
        languages=[preferences.language, *preferences.additional_languages],
        deploy_files=False,
        source=str(source),
        format=INPUT_FORMATS[source.suffix.lower()],
        root=str(source.parent),
        load_imports=False,
        include_imported=False,
        plugins=[],
        competency_questions=[],
        ai={"enabled": False},
        evaluation={
            "robot": "on" if preferences.robot else "off",
            "reasoner": preferences.reasoner,
            "reasoner_timeout": 90,
            "oops": "off",
            "ontocheck": "on" if preferences.ontocheck else "off",
            "ontocheck_network": False,
            "iri_checks": "on" if preferences.iri_checks else "off",
            "iri_network": False,
            "reuse_online": False,
            "reuse_wikidata": False,
            "iri_repositories": False,
            "iri_resolve": False,
            "cdi": "off",
            "si": "off",
        },
    )
    if project:
        project.configure(config)
    started = datetime.now(UTC)
    with temporary_terms() as db_path:
        config.evaluation.iri_db = db_path
        session = FixSession(source, config=config)
        report, ontology, loaded = session.report, session.onto, session.loaded
        web = {"options": preferences.model_dump()}
        if project:
            web["project"] = project.describe(loaded)
            if project.questions:
                from ontoreview.build import load_competency_questions

                cq = load_competency_questions(config, loaded, ontology, report)
                web["questions"] = [
                    {
                        "id": q.id,
                        "question": q.question,
                        "status": q.status,
                        "error": q.error,
                        "columns": q.columns,
                        "rows": [[str(v)[:512] for v in row[:12]] for row in q.rows],
                        "total": q.total_rows,
                    }
                    for q in cq.questions
                ]
        selected = {"rules"}
        if preferences.iri_checks:
            selected.add("iri")
            iri = check_iris(loaded.graph, config.evaluation, source.name, ontology.namespace)
            iri.provenance["database"] = None
            iri.provenance["run_id"] = None
            iri.scope = (
                "Uploaded ontology and bundled vocabulary snapshots. Network lookups are disabled."
            )
            report.external.append(iri)
        if preferences.ontocheck:
            selected.add("ontocheck")
            # Avoid a network download if the bundled spelling dictionary is missing.
            from nltk.data import find

            try:
                find("corpora/stopwords/english")
            except LookupError:
                report.external.append(
                    new_report("ontocheck", error="The bundled spelling dictionary is unavailable.")
                )
            else:
                report.external.append(check_ontocheck(loaded.graph, config.evaluation, source))

        # OWLAPI follows owl:imports independently of the RDF loader.
        if preferences.robot or preferences.reasoner != "off":
            robot_graph = Graph()
            for triple in loaded.graph:
                if triple[1] != OWL.imports:
                    robot_graph.add(triple)
            for name, enabled in (
                ("robot", preferences.robot),
                ("reasoner", preferences.reasoner != "off"),
            ):
                if not enabled:
                    continue
                selected.add(name)
                if not shutil.which("robot"):
                    item = new_report(name, error="The service's ROBOT runtime is unavailable.")
                elif name == "robot":
                    item = run_robot(robot_graph, timeout=90, pull=False)
                else:
                    item = run_reasoner(
                        robot_graph, reasoner=preferences.reasoner, timeout=90, pull=False
                    )
                report.external.append(item)

        from .external_inputs import prepare

        try:
            web["external_inputs"] = prepare(loaded.graph, ontology.namespace)
        except Exception:
            # Optional previews must never prevent an offline assessment.
            pass
        review_outputs(session, options, web, project)
        config.evaluation.iri_db = None
    reasoner = "ELK" if preferences.reasoner == "elk" else "HermiT"
    result = result_dict(
        str(source),
        ontology,
        report,
        config,
        selected,
        started,
        datetime.now(UTC),
    )
    if result.get("schema") != RESULT_SCHEMA:
        raise RuntimeError("Unsupported upstream result schema")
    # Retain the upstream hash without exposing this local source path.
    result["source"]["location"] = source.name
    details = {
        "rules": f"{len(report.rules_run)} built-in rules.",
        "iri": "IRI syntax, ontology headers and bundled vocabulary lookups. Live resolution is separate.",
        "ontocheck": "Local labeling, structural and naming metrics. Online checks are separate.",
        "robot": "ROBOT 1.9.11 standard report. Uploaded axioms only, 90-second limit.",
        "reasoner": f"{reasoner} via ROBOT 1.9.11. Uploaded axioms only, 90-second limit.",
        "oops": "Excluded from offline assessment. External checks require separate consent.",
        "cdi": "Full CDI needs a generality model. Reference alignment is available in Interoperability.",
        "si": "Scientific interoperability needs domain models and reference data that are not configured.",
    }
    for name, evaluation in result["evaluations"].items():
        evaluation["scope"] = details[name]
        if evaluation["status"] == "off":
            evaluation["reason"] = (
                details[name] if name in {"oops", "cdi", "si"} else "Disabled in check settings."
            )
    result["web"] = {
        **web,
        "schema": "ontoreview.web.terms/1",
        "terms": [
            {
                "iri": t.iri,
                "label": t.label,
                "kind": t.kind,
                "definition": t.definition,
                "deprecated": t.deprecated,
                "imported": t.imported,
            }
            for t in ontology.terms.values()
        ],
    }
    fit_result(result)
    return result


def analyse_pair(source: Path, profile: str, alignment: Alignment | None = None) -> dict:
    """Run the upstream comparison or local-reference CDI engine inside a worker."""
    os.environ["DO_NOT_TRACK"] = "1"
    os.environ["ONTOREVIEW_TELEMETRY"] = "off"
    if profile not in {"compare", "interoperability"}:
        raise ValueError("Unsupported pair analysis")
    paths, inputs = unpack_inputs(source)
    # Pair tools compare root files, just like comparing two local sources.
    for path in paths:
        validate_local(path)
    result = {
        "schema": SCHEMAS[profile],
        "inputs": inputs,
        "source": {"sha256": sha256(source.read_bytes()).hexdigest()},
        "finished_at": datetime.now(UTC).isoformat(),
    }
    if profile == "compare":
        from ontoreview.config import Config
        from ontoreview.diff import compare
        from ontoreview.loader import load_ontology

        loaded = [
            load_ontology(p, fmt=INPUT_FORMATS[p.suffix.lower()], load_imports=False) for p in paths
        ]
        changelog = compare(*loaded, config=Config(reason=False, plugins=[]))
        changes = changelog.to_dict()
        web = result["web"] = {}
        result.update(changes=changes, summary=changes["summary"])
        for name, render in (
            ("changes.md", changelog.to_markdown),
            ("changes.html", changelog.to_html),
        ):
            try:
                add_file(web, name, render().encode())
            except ValueError:
                web.setdefault("notes", []).append(name + " exceeds the export size limit.")
        fit_result(result)
    else:
        from ontoreview.loader import load_ontology as load_rdf
        from ontoreview.quality_checks.cdi.core import LocalFileSource, evaluate, load_ontology

        for index, path in enumerate(paths):
            if INPUT_FORMATS[path.suffix.lower()] not in ("xml", "turtle"):
                graph = load_rdf(
                    path, fmt=INPUT_FORMATS[path.suffix.lower()], load_imports=False
                ).graph
                paths[index] = path.with_suffix(".ttl")
                graph.serialize(destination=paths[index], format="turtle")
        alignment = alignment or Alignment()
        result["alignment"] = alignment.model_dump()
        ontology = load_ontology(
            paths[0], namespace="auto", include_properties=not alignment.classes_only
        )
        score, entities, references, matches = evaluate(
            ontology,
            [LocalFileSource(paths[1], c_lex=alignment.c_lex)],
            tau=alignment.tau,
            rho_sub=alignment.rho_sub,
            gamma=alignment.gamma,
            k_max=alignment.k_max,
            backend=None,
            verbose=False,
        )
        # A missing generality model must never be presented as a full CDI/SI score.
        result.update(
            summary=score.to_dict(),
            entities=entities,
            references=references,
            correspondences=[asdict(m) for m in matches],
            coverage="local-reference-alignment",
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Assess a trusted local ontology with offline quality checks"
    )
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    print(json.dumps(assess(args.source), indent=2))
