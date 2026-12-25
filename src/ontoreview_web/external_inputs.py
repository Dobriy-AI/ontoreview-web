"""Build bounded candidates from the assessed root graph, with no network access."""

import io
import re
from urllib.parse import urlsplit

SERVICES = ("oops", "iri", "ols", "endpoints")
QUERY = "SELECT * WHERE {?s ?p ?o} LIMIT 1"


def eligible(url, *, identifier=False):
    """Only plain web addresses. DNS and route checks happen after confirmation."""
    if not url.isascii() or len(url) > 2048 or re.search(r"[\x00-\x20\x7f\\?]", url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        return (
            parts.scheme in (("https", "http") if identifier else ("https",))
            and parts.netloc.lower() in {host, host + ":443"}
            and bool(re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}", host))
            and not host.endswith((".local", ".internal", ".localhost", ".svc", ".cluster"))
        )
    except ValueError:
        return False


class _LimitedXML(io.BytesIO):
    def write(self, data):
        if self.tell() + len(data) > 1024 * 1024:
            raise ValueError("Over 1 MiB")
        return super().write(data)


def prepare(graph, namespace):
    from ontoreview.quality_checks.iri import (
        load_catalog,
        local_namespaces,
        ontology_headers,
        references,
    )
    from ontoreview.quality_checks.iri.providers import needs
    from ontoreview.quality_checks.ontocheck import (
        DUMP_EXTENSIONS,
        DUMP_PREDICATES,
        SPARQL_PREDICATES,
    )
    from rdflib import URIRef

    data = {}
    try:
        stream = _LimitedXML()
        graph.serialize(destination=stream, format="xml")
        data["xml"] = stream.getvalue().decode()
    except Exception:
        # Some RDF graphs have no RDF/XML representation.
        pass
    headers = ontology_headers(graph)
    if len(headers) == 1 and eligible(headers[0]):
        data["iri"] = headers[0]
    endpoints = sorted(
        {
            (kind, str(obj))
            for kind, predicates in (("sparql", SPARQL_PREDICATES), ("dump", DUMP_PREDICATES))
            for predicate in predicates
            for obj in graph.objects(None, predicate)
            if isinstance(obj, URIRef)
            and (kind == "sparql" or any(e in str(obj).lower() for e in DUMP_EXTENSIONS))
        }
    )
    data["endpoints"] = [(kind, url) for kind, url in endpoints if eligible(url)][:10]
    data["endpoints_skipped"] = len(endpoints) - len(data["endpoints"])
    refs = references(graph, local_namespaces(graph, namespace, [], load_catalog()))
    data["ols"] = [
        (iri, sorted(roles))
        for iri, roles in sorted(refs.items())
        if needs(roles) and eligible(iri, identifier=True)
    ][:50]
    data["ols_skipped"] = len(refs) - len(data["ols"])
    return data
