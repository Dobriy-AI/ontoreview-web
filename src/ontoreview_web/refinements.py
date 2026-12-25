"""Bind the upstream FX010 change to the original literal and a reviewed draft."""

import json
from hashlib import sha256

from ontoreview.fixes.ai import DEF_PROPS, _context, refine_definition
from ontoreview.fixes.model import Field_, Suggestion
from rdflib import Literal, URIRef


def candidates(session):
    remaining = 1024 * 1024
    items = []
    for iri, term in sorted(session.onto.terms.items()):
        if term.imported:
            continue
        old = next(
            (
                (p, o)
                for p in DEF_PROPS
                for o in session.graph.objects(URIRef(iri), p)
                if isinstance(o, Literal)
            ),
            None,
        )
        if not old:
            continue
        predicate, literal = old
        context = _context(session.onto, term)
        if len(context) + len(literal) > 6000:
            continue
        suggestion = Suggestion(
            "FX010",
            iri,
            "L",
            "Refined definition: AI draft",
            f"Current definition: {literal}",
            fields=[Field_("definition", "Refined definition", "textarea")],
        )
        item = suggestion.to_dict()
        item.update(
            safe=False,
            yaml=not session.is_linkml or session.yaml_writable(suggestion),
            current=str(literal),
            context=context,
            label=term.label,
            fingerprint=sha256(
                json.dumps([suggestion.id, iri, str(predicate), literal.n3(), context]).encode()
            ).hexdigest(),
        )
        remaining -= len(json.dumps(item))
        if remaining < 0:
            break
        items.append(item)
        if len(items) >= 1000:
            break
    return items


class ReviewedDefinition:
    """Supply only the user-approved text to the upstream fix. Workers have no API access."""

    def __init__(self, decision):
        self.decision = decision

    def generate(self, system, user, schema):
        return self.decision.values

    def describe(self):
        return {"provider": "openai", "model": self.decision.attribution.model}


def apply(session, decision, item):
    if (
        not decision.attribution
        or decision.fingerprint != item["fingerprint"]
        or decision.option
        or decision.values.keys() != {"definition"}
        or not decision.values["definition"].strip()
    ):
        raise ValueError("Unverified definition refinement")
    suggestion = refine_definition(session, item["subject"], ReviewedDefinition(decision))
    if suggestion.id != decision.id:
        raise ValueError("Definition changed")
    session.add(suggestion)
    accepted = session.accept(decision.id, via="review")
    accepted.edited = decision.attribution.edited
