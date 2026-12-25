"""Reproduce the original PyTorch baseline with a local, pinned model directory."""

import json
import os
import sys
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["DO_NOT_TRACK"] = "1"
os.environ["ONTOREVIEW_TELEMETRY"] = "off"

from ontoreview.quality_checks.cdi import core, si

model_path = Path(sys.argv[1]).resolve(strict=True)
fixtures = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
backend = core.ZeroShotNLIBackend(str(model_path), device=-1)
classifier = si.DomainClassifier(backend)
for _ in range(3):
    source = fixtures / "study-design.ttl"
    onto = core.load_ontology(source)
    sources = [core.LocalFileSource(fixtures / name) for name in ("ecology.ttl", "physics.ttl")]
    score, entities, refs, matches = core.evaluate(onto, sources, backend, verbose=False)
    home, why = si.resolve_home_domain(None, core.read_ontology_header(source), classifier)
    result, domains, assignments, _ = si.evaluate_si(
        onto, score, refs, matches, home, why, classifier=classifier
    )
    print(
        json.dumps(
            {
                "align": score.align,
                "gen": score.gen,
                "cdi": score.cdi,
                "si": result.si,
                "normalised": result.si_normalised,
                "home": result.home_domain,
                "fields": [row for row in domains if row["reference_ontologies"]],
                "levels": [row["predicted_level"] for row in entities],
            }
        )
    )
