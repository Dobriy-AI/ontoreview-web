"""Trusted queue dispatcher. Untrusted RDF executes only in isolated Kubernetes Jobs."""

import base64
import hashlib
import io
import json
import logging
import time
from pathlib import Path

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.stream import stream

from .contracts import SCHEMAS, input_limit
from .database import Database, engine_revision
from .projects import ProjectError
from .settings import Settings
from .storage import ObjectStorage
from .worker import MAX_RESULT

log = logging.getLogger(__name__)


def job_manifest(job, settings):
    name = "assessment-" + str(job["id"])
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            "name": name,
            "namespace": settings.worker_namespace,
            "labels": {"app": "ontoreview-assessment"},
        },
        "spec": {
            "backoffLimit": 0,
            "activeDeadlineSeconds": settings.worker_seconds,
            "ttlSecondsAfterFinished": 60,
            "template": {
                "metadata": {"labels": {"app": "ontoreview-assessment"}},
                "spec": {
                    "restartPolicy": "Never",
                    "automountServiceAccountToken": False,
                    "enableServiceLinks": False,
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 10001,
                        "runAsGroup": 10001,
                        "fsGroup": 10001,
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "imagePullSecrets": [{"name": settings.image_pull_secret}]
                    if settings.image_pull_secret
                    else [],
                    "containers": [
                        {
                            "name": "assessment",
                            "image": settings.worker_image,
                            "command": ["python", "-m", "ontoreview_web.worker", "run"],
                            "workingDir": "/work",
                            "env": [
                                {"name": "DO_NOT_TRACK", "value": "1"},
                                {"name": "ONTOREVIEW_TELEMETRY", "value": "off"},
                            ],
                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "readOnlyRootFilesystem": True,
                                "capabilities": {"drop": ["ALL"]},
                            },
                            "resources": {
                                "requests": {"cpu": "250m", "memory": "512Mi"},
                                "limits": {
                                    "cpu": "1",
                                    "memory": "1Gi",
                                    "ephemeral-storage": "512Mi",
                                },
                            },
                            "volumeMounts": [
                                {"name": "work", "mountPath": "/work"},
                                {"name": "tmp", "mountPath": "/tmp"},
                            ],
                        }
                    ],
                    "volumes": [
                        {"name": "work", "emptyDir": {"sizeLimit": "128Mi"}},
                        {"name": "tmp", "emptyDir": {"sizeLimit": "256Mi"}},
                    ],
                },
            },
        },
    }


class KubernetesWorkers:
    def __init__(self, settings):
        config.load_incluster_config()
        self.settings = settings
        self.batch = client.BatchV1Api()
        self.core = client.CoreV1Api()

    def exec(self, pod, operation, payload=None, limit=32768):
        ws = stream(
            self.core.connect_get_namespaced_pod_exec,
            pod,
            self.settings.worker_namespace,
            container="assessment",
            command=["python", "-m", "ontoreview_web.worker", operation],
            stderr=True,
            stdin=payload is not None,
            stdout=True,
            tty=False,
            _preload_content=False,
            _request_timeout=30,
        )
        output = ""
        deadline = time.monotonic() + 45
        try:
            if payload is not None:
                data = json.dumps(payload).encode()
                envelope = str(len(data)).encode() + b"\n" + data
                for offset in range(0, len(envelope), 65536):
                    ws.write_stdin(envelope[offset : offset + 65536])
            while ws.is_open():
                if time.monotonic() > deadline:
                    raise TimeoutError("Worker channel timed out")
                ws.update(timeout=1)
                if ws.peek_stdout():
                    output += ws.read_stdout()
                    if len(output) > limit:
                        raise ValueError("Worker output exceeds limit")
                if ws.peek_stderr():
                    ws.read_stderr()  # Do not retain ontology content or remote traceback.
            if ws.returncode != 0:
                raise RuntimeError("Worker channel failed")
            return output
        finally:
            ws.close()

    def run(self, job, data):
        self.batch.create_namespaced_job(
            self.settings.worker_namespace, job_manifest(job, self.settings)
        )
        deadline = time.monotonic() + self.settings.worker_seconds
        name = "assessment-" + str(job["id"])
        pod = None
        while time.monotonic() < deadline:
            pods = self.core.list_namespaced_pod(
                self.settings.worker_namespace, label_selector="job-name=" + name
            ).items
            if pods and pods[0].status.phase == "Running":
                pod = pods[0].metadata.name
                break
            if pods and pods[0].status.phase == "Failed":
                raise RuntimeError("Worker failed to start")
            time.sleep(2)
        if not pod:
            raise TimeoutError("Worker scheduling timed out")
        self.exec(
            pod,
            "stage",
            {
                "input": base64.b64encode(data).decode(),
                "suffix": Path(job["original_name"]).suffix.lower(),
                "sha256": job["source_sha256"],
                "engine_revision": job["engine_revision"],
                "profile": job.get("profile", "rules"),
                "options": job.get("options", {}),
            },
        )
        while time.monotonic() < deadline:
            status = json.loads(self.exec(pod, "status"))
            if status["state"] == "completed":
                encoded = self.exec(pod, "result", limit=MAX_RESULT * 2)
                result = base64.b64decode(encoded, validate=False)
                if len(result) > MAX_RESULT:
                    raise ValueError("Result exceeds limit")
                return result, status["summary"]
            if status["state"] == "failed":
                code = status.get("error_code", "")
                if code.startswith("project:") and job["original_name"].lower().endswith(".zip"):
                    raise ProjectError(code[8:488])
                raise RuntimeError("Assessment failed")
            time.sleep(2)
        raise TimeoutError("Worker exceeded its deadline")

    def delete(self, job):
        try:
            self.batch.delete_namespaced_job(
                "assessment-" + str(job["id"]),
                self.settings.worker_namespace,
                propagation_policy="Foreground",
            )
        except ApiException as error:
            if error.status != 404:
                raise


def process(job, db, objects, workers, settings):
    result_key = (
        job["source_key"].rsplit("/", 1)[0] + "/result-" + str(job["lease_token"]) + ".json"
    )
    published = False
    try:
        if job["engine_revision"] != engine_revision():
            raise ValueError("Job requires another engine revision")
        profile = job.get("profile", "rules")
        data = objects.read(job["source_key"], input_limit(profile))
        if hashlib.sha256(data).hexdigest() != job["source_sha256"]:
            raise ValueError("Stored input hash mismatch")
        result, summary = workers.run(job, data)
        document = json.loads(result)
        if (
            document.get("schema") != SCHEMAS[profile]
            or document.get("source", {}).get("sha256") != job["source_sha256"]
        ):
            raise ValueError("Invalid result contract")
        if not db.record_result_key(job["id"], job["lease_token"], result_key):
            raise RuntimeError("Job lease expired")
        objects.put(result_key, io.BytesIO(result), "application/json")
        web = document.get("web", {})
        artifacts = {a["name"] for a in web.get("artifacts", []) if a.get("data")}
        output = job.get("options", {}).get("build", {}).get("output", "check")
        export = "ontology.html" if output == "single" else output + ".zip"
        ready = web.get("revision", {}).get("name") in artifacts and (
            output == "check" or export in artifacts
        )
        if output == "site":
            summary = {**summary, "website_ready": "site.zip" in artifacts}
        published = db.complete(
            job["id"], job["lease_token"], result_key, summary, revision_saved=ready
        )
    except ProjectError as exc:
        db.fail(job["id"], job["lease_token"], "project:" + str(exc)[:480])
    except Exception:
        db.fail(job["id"], job["lease_token"], "assessment_failed")
        log.warning("Assessment %s failed", job["id"])
    finally:
        if not published:
            try:
                objects.delete(result_key)
            except Exception:
                log.error("Result cleanup pending for assessment %s", job["id"])
        try:
            workers.delete(job)
        except Exception:
            log.error("Worker cleanup pending for assessment %s", job["id"])


def cleanup_guests(db, objects):
    for row in db.expired_guest_jobs():
        try:
            for key in (row["source_key"], row["result_key"]):
                if key:
                    objects.delete(key)
            db.finish_delete(row["id"])
        except Exception:
            log.warning("Guest cleanup pending for assessment %s", row["id"])
    db.prune_guests()


def main():
    logging.basicConfig(level=logging.INFO)
    settings = Settings()
    if not settings.worker_image:
        raise ValueError("A pinned worker image is required")
    db = Database(settings.database_url.get_secret_value())
    objects = ObjectStorage(settings)
    workers = KubernetesWorkers(settings)
    db.open()
    try:
        while True:
            db.recover_expired()
            cleanup_guests(db, objects)
            job = db.claim(settings.worker_seconds + 120)
            if job:
                process(job, db, objects, workers, settings)
            else:
                time.sleep(2)
    finally:
        db.close()


if __name__ == "__main__":
    main()
