"""Independent offline reference fixtures, numerical parity and incomplete coverage."""

import json
import os
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from ontoreview.quality_checks.cdi import core
from pydantic import ValidationError
from test_service import completed, personal, sign_in
from test_service import service as service

from ontoreview_web import nli
from ontoreview_web.contracts import bundle_inputs
from ontoreview_web.engine import analyse_pair
from ontoreview_web.options import Alignment

FIXTURES = Path(__file__).parent / "fixtures"
FILES = [
    (FIXTURES / name).read_bytes() for name in ("study-design.ttl", "ecology.ttl", "physics.ttl")
]


def evaluate(tmp_path, files=FILES, **settings):
    # All three original filenames intentionally coincide. Identity is by snapshot.
    data = bundle_inputs(
        [
            (
                {
                    "id": uuid4(),
                    "original_name": "ontology.ttl",
                    "source_sha256": sha256(x).hexdigest(),
                },
                x,
            )
            for x in files
        ]
    )
    path = tmp_path / "input.json"
    path.write_bytes(data)
    result = analyse_pair(path, "interoperability", Alignment(**settings))
    assert str(tmp_path) not in json.dumps(result)
    return result


@pytest.mark.skipif(
    not os.environ.get("ONTOREVIEW_NLI_DIR"),
    reason="Install the offline model to compare original results",
)
def test_full_reference_parity(tmp_path):
    result = evaluate(tmp_path, scoring="si")
    # Three repeated upstream PyTorch baselines with the same model and templates.
    assert result["coverage"] == "si", result["notes"]
    assert result["summary"]["gen"] == pytest.approx(0.35272822838684514, abs=1e-5)
    assert result["summary"]["cdi"] == pytest.approx(0.5068224669239747, abs=1e-5)
    assert result["summary"]["align"] == 0.9
    assert result["summary"]["si"] == 2
    assert result["scientific"]["summary"]["home_domain"].startswith("1.2 ")
    assert result["scientific"]["summary"]["si_normalised"] == 2 / 41
    assert result["scientific"]["unrepresented"] == 39
    assert [r["domain"] for r in result["scientific"]["domains"]] == ["1.6", "1.3"]
    assert [r["cdi_delta"] for r in result["scientific"]["domains"]] == pytest.approx(
        [0.46333563209572737, 0.3954705893252514], abs=1e-5
    )
    assert [r["predicted_level"] for r in result["entities"]] == [3, 3, 5, 5]
    assert result["provenance"]["model"]["revision"] == nli.REVISION
    assert {r["sha256"] for r in result["references"]} == {sha256(x).hexdigest() for x in FILES[1:]}


@pytest.fixture
def local_model(monkeypatch):
    # Supply deterministic probabilities to test scoring limits independently of model files.
    model = core.CallableBackend(lambda _: [1, 0, 0, 0, 0])
    model.pipe = lambda texts, **kw: [
        dict(
            labels=kw["candidate_labels"],
            scores=[1 / len(kw["candidate_labels"])] * len(kw["candidate_labels"]),
        )
        for _ in texts
    ]
    model.batch_size = 4
    monkeypatch.setattr(nli, "backend", lambda: model)
    return model


def test_cdi_weights_and_field_overrides(tmp_path, local_model):
    result = evaluate(tmp_path, scoring="cdi", beta=2, theta=1)
    assert result["summary"]["cdi"] == core.cdi_score(0.9, 1, 2)
    assert result["summary"]["interoperable"] is False
    assert result["scientific"] is None
    result = evaluate(
        tmp_path, scoring="si", home_domain="1.2", reference_domains=[["1.6", "1.3"], ["1.2"]]
    )
    assert result["summary"]["si"] == 2
    assert {r["domain"] for r in result["scientific"]["domains"]} == {"1.6", "1.3"}
    assert all(r["source"] == "override" for r in result["scientific"]["assignments"])
    result = evaluate(
        tmp_path, scoring="si", home_domain="1.2", reference_domains=[["1.6"], ["1.3"]], theta_s=1
    )
    # Valid evidence below threshold is a genuine zero.
    assert result["summary"]["si"] == 0
    assert result["scientific"]["domains"]


def test_degraded_scoring_keeps_alignment(tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOREVIEW_NLI_DIR", str(tmp_path))
    result = evaluate(tmp_path, scoring="si")
    assert result["summary"]["align"] == 0.9
    assert result["summary"]["cdi"] is result["summary"]["gen"] is result["summary"]["si"] is None
    assert result["summary"]["interoperable"] is None
    assert "model" in result["notes"][0]
    assert not result["provenance"]["model"]["used"]
    (tmp_path / "onnx").mkdir()
    (tmp_path / "onnx/model.onnx").write_bytes(b"modified")
    assert evaluate(tmp_path, scoring="cdi")["summary"]["cdi"] is None


def test_alignment_only_never_loads_model(tmp_path, monkeypatch):
    monkeypatch.setattr(nli, "backend", lambda: pytest.fail("Unexpected model load"))
    result = evaluate(tmp_path)
    assert result["summary"]["cdi"] is None and result["summary"]["align"] == 0.9
    assert len(result["references"]) == 2


def test_no_misleading_zero_for_incomplete_evidence(tmp_path, local_model):
    for files in ([FILES[1], FILES[2]], [FILES[0], b"<urn:x> <urn:y> <urn:z> ."]):
        result = evaluate(tmp_path, files, scoring="si")
        assert result["summary"]["cdi"] is None and result["summary"]["si"] is None
        assert result["notes"]
    for fields in ([[], []], [["1.2"], ["1.2"]], [["1.3"], []]):
        result = evaluate(tmp_path, scoring="si", home_domain="1.2", reference_domains=fields)
        assert result["summary"]["cdi"] > 0
        assert result["scientific"]["summary"]["si"] is None and result["notes"]
    result = evaluate(
        tmp_path,
        [
            FILES[0]
            .replace(b"dct:title", b"ex:title")
            .replace(b"dct:description", b"ex:description"),
            FILES[1],
        ],
        scoring="si",
    )
    assert result["scientific"] is None
    assert "source field" in result["notes"][0]


def test_timeout_keeps_alignment(tmp_path, local_model, monkeypatch):
    def timeout(*_):
        raise nli.Limit

    monkeypatch.setattr(local_model, "predict_proba", timeout)
    result = evaluate(tmp_path, scoring="si")
    assert result["summary"]["align"] == 0.9 and result["summary"]["cdi"] is None
    assert "time limit" in result["notes"][0]


@pytest.mark.parametrize(
    "settings",
    [
        {"beta": 0},
        {"theta_s": 0},
        {"theta": 1.1},
        {"scoring": "unknown"},
        {"scoring": "si", "home_domain": "9.9"},
        {"scoring": "si", "reference_domains": [["bad"]]},
    ],
)
def test_invalid_settings(settings):
    with pytest.raises(ValidationError):
        Alignment(**settings)


@pytest.mark.integration
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_reference_authorisation_and_independent_snapshots(service):
    client, db, objects, *_ = service
    sign_in(client, db, "bob")
    other = completed(client, db, objects, personal(client), FILES[2])
    sign_in(client, db)
    workspace = personal(client)
    ids = [completed(client, db, objects, workspace, x) for x in FILES]
    base = f"/api/workspaces/{workspace}"
    options = {"scoring": "si", "home_domain": "1.2", "reference_domains": [["1.6"], ["1.3"]]}
    body = {
        "profile": "interoperability",
        "source_job_id": ids[0],
        "reference_job_id": ids[1],
        "additional_reference_job_ids": [ids[2]],
        "alignment": options,
    }
    for change, status in [
        ({"additional_reference_job_ids": [other]}, 404),
        ({"additional_reference_job_ids": [ids[1]]}, 422),
        ({"additional_reference_job_ids": [ids[2]] * 5}, 422),
        ({"additional_reference_job_ids": []}, 422),
        ({"profile": "compare"}, 422),
    ]:
        assert client.post(base + "/analyses", json=body | change).status_code == status
    response = client.post(base + "/analyses", json=body)
    assert response.status_code == 201
    job = db.job(workspace, response.json()["id"])
    assert job["options"]["alignment"] == options
    assert client.delete(base + "/jobs/" + ids[2]).status_code == 204
    snapshots = json.loads(objects.data[job["source_key"]])
    assert [x["job_id"] for x in snapshots["files"]] == ids
    assert [x["sha256"] for x in snapshots["files"]] == [sha256(x).hexdigest() for x in FILES]
