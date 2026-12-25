"""One assessment inside a disposable pod with no network or service credentials.

The trusted dispatcher stages bytes and collects output over the Kubernetes exec
channel. Ontology content never goes through pod logs or Kubernetes objects.
"""

import argparse
import base64
import contextlib
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from .contracts import MAX_BUNDLE, MAX_RESULT, input_limit
from .database import engine_revision
from .engine import INPUT_FORMATS, analyse_pair, assess
from .options import JobOptions
from .projects import ProjectError

WORK = Path("/work")


def stage(payload, directory=WORK):
    suffix = payload["suffix"]
    profile = payload.get("profile", "rules")
    limit = input_limit(profile)
    valid_suffix = suffix in (*INPUT_FORMATS, ".zip") if profile == "rules" else suffix == ".json"
    if not valid_suffix or payload["engine_revision"] != engine_revision():
        raise ValueError("Unsupported worker contract")
    options = JobOptions.model_validate(payload.get("options", {}))
    data = base64.b64decode(payload["input"], validate=True)
    if not data or len(data) > limit or hashlib.sha256(data).hexdigest() != payload["sha256"]:
        raise ValueError("Input size or hash mismatch")
    source = directory / ("input" + suffix)
    source.write_bytes(data)
    temporary = directory / "task.tmp"
    temporary.write_text(
        json.dumps(
            {
                "source": source.name,
                "sha256": payload["sha256"],
                "profile": profile,
                "options": options.model_dump(exclude_defaults=True),
            }
        )
    )
    temporary.replace(directory / "task.json")


def execute(directory=WORK):
    task = json.loads((directory / "task.json").read_text())
    source = directory / task["source"]
    profile = task.get("profile", "rules")
    input_limit(profile)
    valid_suffix = (
        source.suffix in (*INPUT_FORMATS, ".zip")
        if profile == "rules"
        else source.suffix == ".json"
    )
    if source.parent != directory or not valid_suffix:
        raise ValueError("Invalid staged input")
    if hashlib.sha256(source.read_bytes()).hexdigest() != task["sha256"]:
        raise ValueError("Staged input changed")
    # The result goes to the authorized object store, never to operational logs.
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        options = JobOptions.model_validate(task.get("options", {}))
        result = (
            assess(source, options)
            if profile == "rules"
            else analyse_pair(source, profile, options.alignment)
        )
    encoded = json.dumps(result).encode()
    if len(encoded) > MAX_RESULT:
        raise ValueError("Result exceeds limit")
    (directory / "result.json").write_bytes(encoded)
    return {"state": "completed", "summary": result["summary"]}


def write_status(value):
    target = WORK / "status.tmp"
    target.write_text(json.dumps(value))
    target.replace(WORK / "status.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["run", "stage", "status", "result"])
    args = parser.parse_args()
    if args.operation == "stage":
        size = int(sys.stdin.buffer.readline(32))
        if not 0 < size <= MAX_BUNDLE * 2:
            raise ValueError("Staging envelope exceeds limit")
        stage(json.loads(sys.stdin.buffer.read(size)))
        print("staged")
    elif args.operation == "status":
        path = WORK / "status.json"
        print(path.read_text() if path.exists() else '{"state":"waiting"}')
    elif args.operation == "result":
        data = (WORK / "result.json").read_bytes()
        if len(data) > MAX_RESULT:
            raise ValueError("Result exceeds limit")
        print(base64.b64encode(data).decode())
    else:
        while not (WORK / "task.json").exists():
            time.sleep(0.5)
        write_status({"state": "running"})
        try:
            write_status(execute())
        except ProjectError as exc:
            write_status({"state": "failed", "error_code": "project:" + str(exc)[:480]})
        except Exception:
            write_status({"state": "failed", "error_code": "assessment_failed"})
        # Keep the pod alive only until the dispatcher has collected the result.
        # The Kubernetes deadline and deletion enforce cleanup after failures.
        while True:
            time.sleep(1)


if __name__ == "__main__":
    main()
