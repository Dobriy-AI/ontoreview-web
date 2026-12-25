"""One consented operation in a short-lived process with no service credentials."""

import http.client
import ipaddress
import json
import resource
import socket
import ssl
import sys
from urllib.parse import urldefrag, urlencode, urlsplit

from .external_inputs import QUERY, eligible


class Failure(Exception):
    """Only fixed messages, never response bodies or exception details."""


class PinnedHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Resolve once, reject mixed public/private records, and retain SNI and
        # certificate validation for the previewed hostname. Never follow redirects.
        addresses = [
            ipaddress.ip_address(a[4][0])
            for a in socket.getaddrinfo(self.host + ".", 443, socket.AF_INET, socket.SOCK_STREAM)
        ]
        if not addresses or any(
            not ip.is_global or ip.is_multicast or ip.is_reserved for ip in addresses
        ):
            raise Failure("Only public HTTPS addresses are supported.")
        sock = socket.create_connection((str(addresses[0]), 443), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except Exception:
            sock.close()
            raise


def request(url, *, method="GET", body=None, params=None, accept="*/*", missing_ok=False):
    if not eligible(url):
        raise Failure("This address is outside the permitted scope.")
    parts = urlsplit(url)
    path = parts.path or "/"
    if params:
        path += "?" + urlencode(params)
    headers = {"Accept": accept, "User-Agent": "ontoreview (ontology documentation)"}
    if body is not None:
        headers["Content-Type"] = "application/xml"
    conn = PinnedHTTPS(parts.hostname, timeout=18, context=ssl.create_default_context())
    try:
        conn.request(method, path, body=body, headers=headers)
        with conn.getresponse() as response:
            status = response.status
            if status == 429:
                raise Failure("Provider rate limit reached. Try again later.")
            if 300 <= status < 400:
                raise Failure(
                    f"HTTP {status}. Redirects are skipped to keep the request at the approved address."
                )
            if status == 404 and missing_ok:
                return None, ""
            if status != 200:
                raise Failure(f"Provider returned HTTP {status}.")
            if method == "HEAD" or params and "query" in params:
                return b"", ""
            if response.headers.get("Content-Encoding", "identity") != "identity":
                raise Failure("Unsupported response encoding.")
            limit = 2 * 1024 * 1024
            data = response.read(limit + 1)
            if len(data) > limit:
                raise Failure("Response exceeded the 2 MiB limit.")
            return data, response.headers.get("Content-Type", "")
    finally:
        conn.close()


def rdf_content(data):
    if b"\x00" in data or b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise Failure("Unsupported RDF document.")
    return data


def scan(xml, robot):
    from xml.etree import ElementTree

    from ontoreview.quality_checks.oops import OOPS_ENDPOINT, PITFALLS, ROBOT_COVERED
    from ontoreview.report.oops import parse_oops

    codes = ",".join(p for p in PITFALLS if p not in ROBOT_COVERED) if robot else ""
    payload = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<OOPSRequest><OntologyURI></OntologyURI>'
        f"<OntologyContent><![CDATA[{xml.replace(']]>', ']]]]><![CDATA[>')}]]></OntologyContent>"
        f"<Pitfalls>{codes}</Pitfalls><OutputFormat>RDF/XML</OutputFormat></OOPSRequest>"
    )
    body, _ = request(OOPS_ENDPOINT, method="POST", body=payload.encode())
    text = rdf_content(body).decode("utf-8")
    root = ElementTree.fromstring(text)
    if root.tag != "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF" or any(
        el.tag.lower().endswith("}error") for el in root.iter()
    ):
        raise Failure("OOPS! did not return a scan report.")
    items = parse_oops(text)
    rows = []
    for item in items[:50]:
        details = [item.description[:800], item.note[:400], *[s[:256] for s in item.affected[:8]]]
        if len(item.affected) > 8:
            details.append(f"Plus {len(item.affected) - 8} more affected terms.")
        rows.append(
            [
                f"{item.code[:40]} ({item.severity}) {item.name[:150]}",
                "\n".join(filter(None, details)),
            ]
        )
    return f"{len(items)} findings. Showing {len(rows)}.", rows


def resolve(url):
    from ontoreview.quality_checks.iri.http import ACCEPT, ontology_headers, parse_rdf

    data, content_type = request(url, accept=ACCEPT)
    if "html" in content_type.lower() or data.lstrip().lower().startswith(
        (b"<!doctype html", b"<html")
    ):
        return "HTML page returned in place of RDF.", []
    try:
        graph, fmt = parse_rdf(rdf_content(data), urldefrag(url).url, content_type)
    except ValueError:
        raise Failure("The response could not be parsed as RDF.") from None
    headers = ontology_headers(graph)
    result = (
        "Matching ontology IRI."
        if url in headers
        else "Different ontology IRI."
        if headers
        else "No named ontology header."
    )
    return result, [["Format", fmt], *[["Declared IRI", s[:2048]] for s in headers[:5]]]


def search(iri, roles):
    from ontoreview.quality_checks.iri.providers import OLS_API, needs

    rows = []
    for kind, _ in needs(roles):
        data, _ = request(
            f"{OLS_API}/{kind}/findByIdAndIsDefiningOntology",
            params={"iri": iri},
            accept="application/json",
            missing_ok=True,
        )
        obj = json.loads(data) if data is not None else {}
        entries = obj.get("_embedded", {}).get(kind) or [obj]
        hit = next((x for x in entries if x.get("iri") == iri), None)
        if not hit:
            return "No exact match in OLS.", []
        status = {True: "Deprecated", False: "Current", None: "Unknown"}.get(
            hit.get("is_obsolete"), "Unknown"
        )
        rows.extend(
            [
                [kind.capitalize(), str(hit.get("label") or iri)[:512]],
                ["Status", status],
                [
                    "Ontology",
                    str(hit.get("ontology_iri") or hit.get("ontology_name") or "Unknown")[:512],
                ],
            ]
        )
        if hit.get("term_replaced_by"):
            rows.append(["Replacement", str(hit["term_replaced_by"])[:512]])
    return "Exact match in OLS.", rows


def check(target):
    try:
        kind = target["kind"]
        if kind == "oops":
            message, rows = scan(target["xml"], target["robot"])
        elif kind == "ols":
            message, rows = search(target["url"], target["roles"])
        elif kind == "iri":
            message, rows = resolve(target["url"])
        elif kind in {"sparql", "dump"}:
            if kind == "sparql":
                request(target["url"], params={"query": QUERY})
            else:
                request(target["url"], method="HEAD")
            message, rows = "Accessible (HTTP 200).", []
        else:
            raise Failure("Unsupported check.")
        return {"state": "completed", "message": message, "rows": rows}
    except Failure as exc:
        message = str(exc)
    except TimeoutError:
        message = "The provider timed out."
    except (OSError, http.client.HTTPException):
        message = "Could not reach the provider over HTTPS."
    except Exception:
        message = "The provider returned an invalid response."
    return {"state": "failed", "message": message, "rows": []}


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (240 * 1024**2, 240 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 12))
    outcome = check(json.load(sys.stdin))
    # PostgreSQL JSONB rejects NUL and unmatched surrogate code points.
    for row in outcome["rows"]:
        for index, value in enumerate(row):
            row[index] = value.replace("\x00", "").encode("utf-8", "replace").decode()
    print(json.dumps(outcome))
