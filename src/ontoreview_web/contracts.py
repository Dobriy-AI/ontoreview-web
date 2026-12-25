"""Versioned, bounded inputs and results shared by the API and workers."""

import base64
import hashlib
import json
from pathlib import Path

MAX_INPUT = 10 * 1024 * 1024
MAX_BUNDLE = 3 * MAX_INPUT
MAX_REFERENCES = 5
MAX_RESULT = 16 * 1024 * 1024
SCHEMAS = {
    "rules": "ontoreview.evaluation/1",
    "compare": "ontoreview.web.comparison/1",
    "interoperability": "ontoreview.web.interoperability/1",
}
FORMATS = {
    ".ttl": "turtle",
    ".rdf": "xml",
    ".owl": "xml",
    ".xml": "xml",
    ".yaml": "linkml",
    ".yml": "linkml",
    ".nt": "nt",
    ".n3": "n3",
    ".jsonld": "json-ld",
}


def input_limit(profile):
    if profile not in SCHEMAS:
        raise ValueError("Unknown assessment profile")
    return MAX_INPUT if profile == "rules" else MAX_BUNDLE


def bundle_inputs(inputs):
    """Snapshot the authorized inputs so deleting a prior run cannot break this run."""
    files = []
    total = 0
    for job, data in inputs:
        total += len(data)
        if not 0 < len(data) <= MAX_INPUT:
            raise ValueError("Input size exceeds limit")
        digest = hashlib.sha256(data).hexdigest()
        if digest != job["source_sha256"]:
            raise ValueError("Stored input hash mismatch")
        files.append(
            {
                "name": job["original_name"],
                "job_id": str(job["id"]),
                "sha256": digest,
                "data": base64.b64encode(data).decode(),
            }
        )
    if not 2 <= len(files) <= 1 + MAX_REFERENCES or total > 2 * MAX_INPUT:
        raise ValueError("Unsupported input count or size")
    return json.dumps({"schema": "ontoreview.web.inputs/1", "files": files}).encode()


def unpack_inputs(source):
    document = json.loads(source.read_bytes())
    files = document.get("files", [])
    if (
        document.get("schema") != "ontoreview.web.inputs/1"
        or not 2 <= len(files) <= 1 + MAX_REFERENCES
    ):
        raise ValueError("Unsupported input bundle")
    paths, provenance = [], []
    total = 0
    for index, item in enumerate(files):
        suffix = Path(item["name"]).suffix.lower()
        if suffix not in FORMATS and suffix != ".zip":
            raise ValueError("Unsupported input format")
        data = base64.b64decode(item["data"], validate=True)
        total += len(data)
        if (
            total > 2 * MAX_INPUT
            or not 0 < len(data) <= MAX_INPUT
            or hashlib.sha256(data).hexdigest() != item["sha256"]
        ):
            raise ValueError("Input size or hash mismatch")
        path = source.parent / (f"ontology-{index}" + suffix)
        path.write_bytes(data)
        if suffix == ".zip":
            from .projects import unpack

            folder = path.with_suffix(".project")
            manifest = unpack(path, folder)
            path = folder / manifest.root
        paths.append(path)
        provenance.append({key: item[key] for key in ("name", "job_id", "sha256")})
    return paths, provenance
