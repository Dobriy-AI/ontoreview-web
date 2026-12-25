"""Compare hosted fix previews with the pinned offline session."""

import json
import signal
import time
from pathlib import Path

import pytest
from ontoreview.config import Config
from ontoreview.fixes import FixSession
from test_toolkit import decision, files, run

from ontoreview_web import outputs

SOURCE = Path(__file__).parent / "fixtures" / "impact.ttl"


def by_rule(web, rule):
    return next(s for s in web["suggestions"] if s["rule"] == rule)


@pytest.mark.parametrize("disabled", [[], ["OR013"]])
def test_precheck_matches_original_options_without_applying_them(disabled):
    original = SOURCE.read_bytes()
    offline = FixSession(SOURCE, config=Config(checks={"disable": disabled}, load_imports=False))
    offline.precheck()
    web = run(SOURCE, rules={rule: "off" for rule in disabled})["web"]
    for item in web["suggestions"]:
        suggestion = offline.get(item["id"])
        assert item["checked"] == suggestion.checked
        assert item["fingerprint"] == outputs.describe(suggestion, offline)["fingerprint"]
    first, second = by_rule(web, "OR024")["checked"]["options"]
    assert first["fixed"][0].startswith("OR024 ")
    assert (
        first["new_findings"] == [] if disabled else first["new_findings"][0].startswith("OR013 ")
    )
    assert second["fixed"] and not second["new_findings"]
    assert by_rule(web, "FX001")["checked"]["options"] == [{"fixed": [], "new_findings": []}]
    assert "revision" not in web
    assert not any(name.startswith("ontology-v1") for name in files(web))
    assert SOURCE.read_bytes() == original


def test_revised_copy_still_checks_the_combined_changes():
    original = SOURCE.read_bytes()
    web = run(SOURCE)["web"]
    fixes = [decision(by_rule(web, rule), {}) for rule in ["OR024", "OR010"]]
    result = run(SOURCE, fixes=fixes)["web"]
    assert result["revision"]["applied"] == 2
    assert any(msg.startswith("OR013 ") for msg in result["revision"]["new"])
    assert {"OR010", "OR024"} <= {msg.split()[0] for msg in result["revision"]["fixed"]}
    assert SOURCE.read_bytes() == original


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="Linux worker timer")
def test_timed_out_preview_is_unavailable_without_losing_assessment(monkeypatch):
    before = signal.getsignal(signal.SIGALRM)
    precheck = FixSession.precheck
    interrupted = []

    def slow(self, suggestions):
        assert len(suggestions) == 1
        if suggestions[0].rule == "OR024":
            time.sleep(2)
            interrupted.append(False)
        precheck(self, suggestions)

    monkeypatch.setattr(FixSession, "precheck", slow)
    monkeypatch.setattr(outputs, "PREVIEW_SECONDS", 0.15)
    web = run(SOURCE)["web"]
    assert by_rule(web, "OR024")["checked"] == {"unavailable": "timeout"}
    assert "quality.html" in files(web)
    assert not interrupted
    assert signal.getsignal(signal.SIGALRM) == before
    assert signal.getitimer(signal.ITIMER_REAL) == (0, 0)


def test_failed_preview_never_invents_zero_changes(monkeypatch):
    precheck = FixSession.precheck

    def fail_one(self, suggestions):
        assert len(suggestions) == 1 and not self.accepted
        if suggestions[0].rule == "OR010":
            raise ValueError("private failure")
        precheck(self, suggestions)

    monkeypatch.setattr(FixSession, "precheck", fail_one)
    web = run(SOURCE)["web"]
    assert by_rule(web, "OR010")["checked"] == {"unavailable": "error"}
    assert "private failure" not in json.dumps(web)
    assert by_rule(web, "OR024")["checked"]["options"][0]["new_findings"]


def test_exhausted_preview_budget_preserves_triples(monkeypatch):
    monkeypatch.setattr(outputs, "PREVIEW_BUDGET", 0)
    web = run(SOURCE)["web"]
    assert by_rule(web, "OR024")["checked"] == {"unavailable": "budget"}
    assert by_rule(web, "OR024")["options"][0]["remove"]


def test_previews_yield_space_to_downloads_and_fixes(monkeypatch):
    item = {
        "id": "test",
        "options": [{"add": []}],
        "checked": {"options": [{"fixed": ["long" * 500], "new_findings": []}]},
    }
    web = {"suggestions": [item]}
    monkeypatch.setattr(outputs, "MAX_RESULT", 2000)
    outputs.add_file(web, "quality.html", b"x" * 800)
    result = {"web": web}
    outputs.fit_result(result)
    assert web["suggestions"] == [item] and item["checked"] == {"unavailable": "size"}
    assert "quality.html" in files(web)
    assert len(json.dumps(result)) <= 2000
