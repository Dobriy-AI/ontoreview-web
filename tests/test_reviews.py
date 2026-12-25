import base64
import json
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest

from ontoreview_web.contracts import SCHEMAS, bundle_inputs, unpack_inputs
from ontoreview_web.database import engine_revision
from ontoreview_web.worker import execute, stage

FIXTURE = Path(__file__).parent / "fixtures" / "example.ttl"


def packed(first, second):
    return bundle_inputs(
        [
            (
                {"id": uuid4(), "original_name": name, "source_sha256": sha256(data).hexdigest()},
                data,
            )
            for name, data in [("previous.ttl", first), ("current.ttl", second)]
        ]
    )


@pytest.mark.parametrize("profile", ["compare", "interoperability"])
def test_pair_profiles_run_upstream_without_network_and_retain_input_hashes(tmp_path, profile):
    original = FIXTURE.read_bytes()
    changed = original + b'\nex:Report rdfs:label "Report" .\nex:NewClass a owl:Class .\n'
    bundle = packed(original, changed)
    stage(
        {
            "suffix": ".json",
            "profile": profile,
            "engine_revision": engine_revision(),
            "input": base64.b64encode(bundle).decode(),
            "sha256": sha256(bundle).hexdigest(),
        },
        tmp_path,
    )
    assert execute(tmp_path)["state"] == "completed"
    result = json.loads((tmp_path / "result.json").read_bytes())
    assert result["schema"] == SCHEMAS[profile]
    assert result["source"]["sha256"] == sha256(bundle).hexdigest()
    assert [item["sha256"] for item in result["inputs"]] == [
        sha256(original).hexdigest(),
        sha256(changed).hexdigest(),
    ]
    if profile == "compare":
        assert {file["name"] for file in result["web"]["artifacts"]} == {
            "changes.md",
            "changes.html",
        }
        assert result["summary"] == {"added": 1, "removed": 0, "modified": 1}
        assert result["changes"]["modified"][0]["iri"].endswith("Report")
    else:
        assert result["alignment"]["tau"] == 0.5
        assert result["summary"]["align"] == 1
        assert result["summary"]["n_aligned_entities"] == 2
        assert result["summary"]["cdi"] is None
        assert result["summary"]["gen"] is None
        assert all(row["method"] == "shared-iri" for row in result["entities"])
    assert str(tmp_path) not in json.dumps(result)


def test_bundle_rejects_modified_input_and_never_uses_supplied_paths(tmp_path):
    data = FIXTURE.read_bytes()
    bundle = json.loads(packed(data, data))
    bundle["files"][0]["name"] = "../../escaped.ttl"
    source = tmp_path / "input.json"
    source.write_text(json.dumps(bundle))
    paths, _ = unpack_inputs(source)
    assert all(path.parent == tmp_path for path in paths)
    bundle["files"][1]["sha256"] = "changed"
    source.write_text(json.dumps(bundle))
    with pytest.raises(ValueError, match="hash mismatch"):
        unpack_inputs(source)


def test_worker_rejects_unknown_profiles_and_wrong_profile_formats(tmp_path):
    for profile, suffix in [("other", ".ttl"), ("rules", ".json"), ("compare", ".ttl")]:
        with pytest.raises(ValueError):
            stage(
                {"profile": profile, "suffix": suffix, "engine_revision": engine_revision()},
                tmp_path,
            )
