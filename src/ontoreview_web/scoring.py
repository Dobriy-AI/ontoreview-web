"""Upstream CDI and SI over the same immutable, workspace-authorised snapshots."""

from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

from ontoreview.quality_checks.cdi import core, si

from . import nli
from .database import engine_revision


def model_for(ontology, sources, notes):
    definitions = {text.strip() for text in ontology.definitions.values() if text.strip()}
    if not definitions:
        notes.append("CDI needs at least one source class definition.")
    elif any(not source.ref.terms for source in sources):
        notes.append("A reference has no classes or properties. Choose another reference.")
    elif len(definitions) > 200 or any(len(text) > 16000 for text in definitions):
        notes.append(
            "Scoring supports up to 200 distinct definitions of at most 16,000 characters each."
        )
    else:
        try:
            return nli.backend()
        except Exception:
            notes.append(
                "The offline model could not be verified or loaded. Alignment is still available."
            )
    return None


def scientific(ontology, score, references, matches, model, options, notes):
    classifier = si.DomainClassifier(model)
    header = core.read_ontology_header(ontology.path)
    if not options.home_domain and not (header["title"] or header["description"]):
        notes.append("Choose the source field or provide an ontology title or description.")
        return None
    home, why = si.resolve_home_domain(options.home_domain, header, classifier)
    overrides = {
        f"file:{index}": fields
        for index, fields in enumerate(options.reference_domains, 1)
        if fields
    }
    result, domains, assignments, _ = si.evaluate_si(
        ontology,
        score,
        references,
        matches,
        home,
        why,
        overrides=overrides,
        classifier=classifier,
        p_min=options.p_min,
        theta_s=options.theta_s,
    )
    evidence = [row for row in domains if row["reference_ontologies"]]
    report = {
        "summary": result.to_dict(),
        "assignments": assignments,
        "domains": evidence,
        "unrepresented": len(domains) - len(evidence),
    }
    if result.n_ignored_no_domain:
        notes.append(
            "Some references have no confident field assignment. Set their fields to complete SI."
        )
    elif not evidence:
        notes.append("SI needs a reference in a field outside the source field.")
    if result.n_ignored_no_domain or not evidence:
        for key in ("si", "si_normalised", "interoperable"):
            report["summary"][key] = None
    return report


def score_references(paths, inputs, options):
    if options.reference_domains and len(options.reference_domains) != len(paths) - 1:
        raise ValueError("Reference field count mismatch")
    ontology = core.load_ontology(
        paths[0], namespace="auto", include_properties=not options.classes_only
    )
    sources = []
    for index, path in enumerate(paths[1:], 1):
        source = core.LocalFileSource(path, c_lex=options.c_lex)
        # ZIP projects can share the same root filename. Keep each reference distinct.
        source.id = f"file:{index}"
        sources.append(source)
    notes = []
    full = options.scoring != "alignment"
    model = model_for(ontology, sources, notes) if full else None
    params = dict(
        tau=options.tau,
        rho_sub=options.rho_sub,
        gamma=options.gamma,
        k_max=options.k_max,
        beta=options.beta,
        theta=options.theta,
        verbose=False,
    )
    try:
        evaluation = core.evaluate(ontology, sources, backend=model, **params)
    except Exception as exc:
        if model is None:
            raise
        notes.append(
            "The model reached the scoring time limit."
            if isinstance(exc, nli.Limit)
            else "The model could not finish scoring definitions. Alignment is still available."
        )
        model = None
        evaluation = core.evaluate(ontology, sources, backend=None, **params)
    score, entities, references, matches = evaluation
    for row in references:
        index = int(row["id"].removeprefix("file:"))
        row.update(name=inputs[index]["name"], sha256=inputs[index]["sha256"])
        # A generated staging filename is not scientific metadata.
        if row["title"] == Path(paths[index]).name:
            row["title"] = ""
    if full and score.n_defined_classes and score.n_defined_classes < score.n_classes:
        notes.append(
            f"{score.n_classes - score.n_defined_classes} classes lack definitions. They contribute zero to generality under the upstream formula."
        )
    summary = score.to_dict()
    if not model:
        summary["interoperable"] = None
    report = None
    if options.scoring == "si" and model:
        try:
            report = scientific(ontology, score, references, matches, model, options, notes)
        except Exception:
            notes.append(
                "Scientific field classification could not finish. Choose fields manually and retry."
            )
    if not ontology.entities or not any(source.ref.terms for source in sources):
        summary["align"] = None
        notes.append("Alignment needs named source entities and a non-empty reference.")
    coverage = "local-reference-alignment"
    if model:
        coverage = "cdi"
        if report and report["summary"]["si"] is not None:
            coverage = "si"
    summary["scoring"] = options.scoring
    summary["si"] = report["summary"]["si"] if report else None
    return dict(
        alignment=options.model_dump(),
        summary=summary,
        entities=entities,
        references=references,
        correspondences=[asdict(m) for m in matches],
        coverage=coverage,
        scientific=report,
        notes=notes,
        provenance={
            "engine_revision": engine_revision(),
            "engine_version": version("ontoreview"),
            "model": {
                "id": nli.MODEL,
                "revision": nli.REVISION,
                "sha256": nli.FILES["onnx/model.onnx"],
                "runtime": "ONNX Runtime " + version("onnxruntime"),
                "used": model is not None,
            }
            if full
            else None,
        },
    )
