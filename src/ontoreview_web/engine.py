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
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import entry_points
from pathlib import Path

from .contracts import SCHEMAS, unpack_inputs

RESULT_SCHEMA = "ontoreview.evaluation/1"
INPUT_FORMATS = {".ttl": "turtle", ".rdf": "xml", ".owl": "xml"}


def assess(source: Path) -> dict:
    """Run upstream local checks without discovering local configuration.

    Caller supplies a local Turtle or RDF/XML file. Extensions determine format,
    so an OWL file encoded as Turtle must use .ttl. Imports and network checks
    remain disabled. ROBOT and HermiT evaluate only the uploaded axioms.
    """
    source = source.resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in INPUT_FORMATS:
        raise ValueError("Expected a local .ttl, .rdf or .owl ontology file")
    if entry_points(group="ontoreview.plugins"):
        raise RuntimeError("The worker environment must not contain OntoReview plugins")

    # Set before importing the engine, and do not inherit an opt-in setting.
    os.environ["DO_NOT_TRACK"] = "1"
    os.environ["ONTOREVIEW_TELEMETRY"] = "off"

    from ontoreview.cli_evaluate import result_dict
    from ontoreview.config import Config
    from ontoreview.loader import load_ontology
    from ontoreview.model.extract import extract
    from ontoreview.quality_checks import run_checks
    from ontoreview.quality_checks.iri import check_iris
    from ontoreview.quality_checks.logical_consistency import run_reasoner
    from ontoreview.quality_checks.ontocheck import check_ontocheck
    from ontoreview.quality_checks.robot import run_robot
    from ontoreview.report.models import new_report
    from rdflib import Graph
    from rdflib.namespace import OWL

    config = Config(
        source=str(source),
        format=INPUT_FORMATS[source.suffix.lower()],
        root=str(source.parent),
        load_imports=False,
        include_imported=False,
        plugins=[],
        competency_questions=[],
        ai={"enabled": False},
        evaluation={
            "robot": "on",
            "reasoner": "hermit",
            "reasoner_timeout": 90,
            "oops": "off",
            "ontocheck": "on",
            "ontocheck_network": False,
            "iri_checks": "on",
            "iri_network": False,
            "reuse_online": False,
            "reuse_wikidata": False,
            "iri_repositories": False,
            "iri_resolve": False,
            "cdi": "off",
            "si": "off",
        },
    )
    started = datetime.now(UTC)
    loaded = load_ontology(source, fmt=config.format, load_imports=False)
    ontology = extract(loaded, config)
    # OR029 opens the term cache during the built-in checks. Both it and the
    # IRI evaluator must use the same disposable database for this upload.
    with tempfile.TemporaryDirectory(prefix="iri-") as scratch:
        config.evaluation.iri_db = str(Path(scratch) / "terms.sqlite3")
        report = run_checks(ontology, loaded.graph, config)
        report.external.append(
            check_iris(loaded.graph, config.evaluation, source.name, ontology.namespace)
        )
    iri = report.external[-1]
    iri.provenance["database"] = None
    iri.provenance["run_id"] = None
    iri.scope = "Uploaded ontology and bundled vocabulary snapshots. Network lookups are disabled."
    config.evaluation.iri_db = None
    # OntoCheck otherwise attempts an NLTK download on first import.
    from nltk.data import find

    try:
        find("corpora/stopwords/english")
    except LookupError:
        report.external.append(
            new_report("ontocheck", error="The bundled spelling dictionary is unavailable.")
        )
    else:
        report.external.append(check_ontocheck(loaded.graph, config.evaluation, source))

    # OWLAPI follows owl:imports independently of the RDF loader. Strip only
    # import declarations from its disposable input, preserving the graph used
    # by built-in and IRI checks and the original upload/hash.
    robot_graph = Graph()
    for triple in loaded.graph:
        if triple[1] != OWL.imports:
            robot_graph.add(triple)
    if shutil.which("robot"):
        report.external.extend(
            [
                run_robot(robot_graph, timeout=90, pull=False),
                run_reasoner(robot_graph, reasoner="hermit", timeout=90, pull=False),
            ]
        )
    else:
        report.external.extend(
            new_report(tool, error="The service's ROBOT runtime is unavailable.")
            for tool in ("robot", "reasoner")
        )
    result = result_dict(
        str(source),
        ontology,
        report,
        config,
        {"rules", "iri", "ontocheck", "robot", "reasoner"},
        started,
        datetime.now(UTC),
    )
    if result.get("schema") != RESULT_SCHEMA:
        raise RuntimeError("Unsupported upstream result schema")
    # Retain the upstream hash without exposing this local source path.
    result["source"]["location"] = source.name
    details = {
        "rules": f"{len(report.rules_run)} built-in rules.",
        "iri": "IRI syntax, ontology headers and bundled vocabulary lookups. Online resolution is disabled.",
        "ontocheck": "Local labeling, structural and naming metrics. Endpoint checks and class search are not configured.",
        "robot": "ROBOT 1.9.11 standard report. Uploaded axioms only, 90-second limit.",
        "reasoner": "HermiT via ROBOT 1.9.11. Uploaded axioms only, 90-second limit.",
        "oops": "External ontology submission is not enabled.",
        "cdi": "Full CDI needs a generality model. Reference alignment is available in Interoperability.",
        "si": "Scientific interoperability needs domain models and reference data that are not configured.",
    }
    for name, evaluation in result["evaluations"].items():
        evaluation["scope"] = details[name]
        if evaluation["status"] == "off":
            evaluation["reason"] = details[name]
    result["web"] = {
        "schema": "ontoreview.web.terms/1",
        "terms": [
            {
                "iri": t.iri,
                "label": t.label,
                "kind": t.kind,
                "definition": t.definition,
                "deprecated": t.deprecated,
            }
            for t in ontology.terms.values()
        ],
    }
    return result


def analyse_pair(source: Path, profile: str) -> dict:
    """Run the upstream comparison or local-reference CDI engine inside a worker."""
    os.environ["DO_NOT_TRACK"] = "1"
    os.environ["ONTOREVIEW_TELEMETRY"] = "off"
    if profile not in {"compare", "interoperability"}:
        raise ValueError("Unsupported pair analysis")
    paths, inputs = unpack_inputs(source)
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

        loaded = [load_ontology(p, fmt=INPUT_FORMATS[p.suffix], load_imports=False) for p in paths]
        changes = compare(*loaded, config=Config(reason=False, plugins=[])).to_dict()
        result.update(changes=changes, summary=changes["summary"])
    else:
        from ontoreview.quality_checks.cdi.core import LocalFileSource, evaluate, load_ontology

        ontology = load_ontology(paths[0], namespace="auto")
        score, entities, references, matches = evaluate(
            ontology,
            [LocalFileSource(paths[1])],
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
