"""Initial rules-only contract, for trusted local fixtures and isolated workers.

This module is not a sandbox or a public upload endpoint. The service must run
untrusted input in a disposable worker with filesystem and network restrictions.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import entry_points
from pathlib import Path

from .contracts import SCHEMAS, unpack_inputs

RESULT_SCHEMA = "ontoreview.evaluation/1"
INPUT_FORMATS = {".ttl": "turtle", ".rdf": "xml", ".owl": "xml"}


def assess(source: Path) -> dict:
    """Run upstream built-in rules without discovering local configuration.

    Caller supplies a local Turtle or RDF/XML file. Extensions determine format,
    so an OWL file encoded as Turtle must use .ttl. External evaluators are off
    in this initial compatibility profile, and remain visible as off in results.
    """
    source = source.resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in INPUT_FORMATS:
        raise ValueError("Expected a local .ttl, .rdf or .owl ontology file")
    if entry_points(group="ontoreview.plugins"):
        raise RuntimeError("The worker environment must not contain OntoReview plugins")

    # Set before importing the engine, and do not inherit an opt-in setting.
    os.environ["DO_NOT_TRACK"] = "1"
    os.environ["ONTOREVIEW_TELEMETRY"] = "off"

    from ontoreview.build import check
    from ontoreview.cli_evaluate import result_dict
    from ontoreview.config import Config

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
            "robot": "off",
            "reasoner": "off",
            "oops": "off",
            "ontocheck": "off",
            "ontocheck_network": False,
            "iri_checks": "off",
            "iri_network": False,
            "iri_repositories": False,
            "iri_resolve": False,
            "cdi": "off",
            "si": "off",
        },
    )
    started = datetime.now(UTC)
    ontology, report = check(config=config)
    result = result_dict(
        str(source),
        ontology,
        report,
        config,
        {"rules"},
        started,
        datetime.now(UTC),
    )
    if result.get("schema") != RESULT_SCHEMA:
        raise RuntimeError("Unsupported upstream result schema")
    # Retain the upstream hash without exposing this local source path.
    result["source"]["location"] = source.name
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
        description="Assess a trusted local ontology with built-in rules"
    )
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    print(json.dumps(assess(args.source), indent=2))
