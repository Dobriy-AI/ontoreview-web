import base64
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest

from ontoreview_web.database import engine_revision
from ontoreview_web.dispatcher import job_manifest, process
from ontoreview_web.settings import Settings
from ontoreview_web.worker import execute, stage

FIXTURE = Path(__file__).parent / "fixtures" / "example.ttl"


def payload(data=None):
    data = FIXTURE.read_bytes() if data is None else data
    return {
        "suffix": ".ttl",
        "input": base64.b64encode(data).decode(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "engine_revision": engine_revision(),
    }


def test_worker_stages_and_runs_the_actual_engine(tmp_path):
    stage(payload(), tmp_path)
    status = execute(tmp_path)
    result = json.loads((tmp_path / "result.json").read_bytes())
    assert status["state"] == "completed"
    assert status["summary"]["raw_findings"] > 0
    assert result["source"]["sha256"] == payload()["sha256"]
    assert result["evaluations"]["rules"]["status"] == "ran"


@pytest.mark.parametrize(
    "field,value", [("suffix", "/../secret"), ("sha256", "wrong"), ("engine_revision", "wrong")]
)
def test_worker_rejects_changed_contract(tmp_path, field, value):
    task = payload()
    task[field] = value
    with pytest.raises(ValueError):
        stage(task, tmp_path)
    assert not (tmp_path / "task.json").exists()


def test_worker_rejects_modified_staged_input(tmp_path):
    stage(payload(), tmp_path)
    (tmp_path / "input.ttl").write_text("modified")
    with pytest.raises(ValueError, match="changed"):
        execute(tmp_path)


def test_job_has_no_credentials_and_uses_disposable_storage():
    settings = Settings(
        database_url="postgresql://unused",
        session_secret="x" * 32,
        worker_image="registry.example/worker@sha256:" + "a" * 64,
    )
    manifest = job_manifest({"id": uuid4()}, settings)
    spec = manifest["spec"]["template"]["spec"]
    container = spec["containers"][0]
    assert not spec["automountServiceAccountToken"]
    assert not spec["enableServiceLinks"]
    assert spec["securityContext"]["runAsNonRoot"]
    assert container["securityContext"]["readOnlyRootFilesystem"]
    assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert all("emptyDir" in volume for volume in spec["volumes"])
    assert set(e["name"] for e in container["env"]) == {"DO_NOT_TRACK", "ONTOREVIEW_TELEMETRY"}
    assert manifest["spec"]["backoffLimit"] == 0
    assert manifest["spec"]["activeDeadlineSeconds"] == 300


def test_dispatcher_rejects_changed_object_and_cleans_worker():
    class DB:
        failed = False

        def fail(self, *_):
            self.failed = True

    class Objects:
        def read(self, *_):
            return b"changed"

        def delete(self, key):
            pass

    class Workers:
        deleted = False

        def run(self, *_):
            pytest.fail("Must not run changed input")

        def delete(self, job):
            self.deleted = True

    db, workers = DB(), Workers()
    settings = Settings(database_url="postgresql://unused", session_secret="x" * 32)
    process(
        {
            "id": uuid4(),
            "lease_token": uuid4(),
            "source_key": "owned/input.ttl",
            "source_sha256": payload()["sha256"],
            "engine_revision": engine_revision(),
        },
        db,
        Objects(),
        workers,
        settings,
    )
    assert db.failed and workers.deleted
