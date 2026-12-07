import hashlib
import json

import pytest

from testforge.web_execution import WebSelectionError, run_beta_check, run_web_suite
from testforge.web_suites.loader import load_suite_bytes
from testforge.web_suites.profiles import WebProfile


SUITE_BYTES = b"""schema_version: 1
id: sample
title: Sample
tests:
  - id: first
    title: First
    steps:
      - action: goto
        path: /
      - action: assert_url
        path: /
  - id: second
    title: Second
    steps:
      - action: goto
        path: /
      - action: assert_url
        path: /
"""
def _selection():
    profile = WebProfile(
        id="sample",
        base_url="http://127.0.0.1:8765",
        allowed_origins=["http://127.0.0.1:8765"],
        allowed_paths=["/"],
    )
    suite = load_suite_bytes(SUITE_BYTES, "suite.yml")
    return profile, suite


def test_service_runs_selected_suite_once_and_returns_report_metadata(tmp_path, monkeypatch):
    profile, suite = _selection()
    import testforge.web_suites.runner as runner_module
    calls = []

    async def fake_run(actual_profile, tests, journal=None):
        calls.append((actual_profile.id, [test.id for test in tests], journal))
        return [{"id": tests[0].id, "status": "blocked", "duration_ms": 4,
                 "code": "BROWSER_SETUP_FAILED", "steps": []}]

    monkeypatch.setattr(runner_module, "run_tests", fake_run)
    outcome = run_web_suite(
        profile, suite, suite_bytes=SUITE_BYTES, test_id="second",
        runs_root=tmp_path / "runs",
    )

    assert outcome.exit_code == 2
    assert outcome.terminal_status == "blocked"
    assert outcome.report_path.name == "suite-result.json"
    assert outcome.artifact_id == outcome.report_path.parent.name
    assert outcome.needs_chromium is True
    assert len(calls) == 1
    assert calls[0][0:2] == ("sample", ["second"])
    report = json.loads(outcome.report_path.read_text(encoding="utf-8"))
    assert report["suite_sha256"] == hashlib.sha256(SUITE_BYTES).hexdigest()
    assert report["tests"][0]["id"] == "second"


def test_invalid_generic_selection_fails_before_artifacts_or_runner_import(tmp_path, monkeypatch):
    profile, suite = _selection()

    with pytest.raises(WebSelectionError, match="Unknown test ID: missing"):
        run_web_suite(
            profile, suite, suite_bytes=SUITE_BYTES, test_id="missing",
            runs_root=tmp_path / "runs",
        )

    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("options", [
    {"suite": "arbitrary", "use_profile": True},
    {"suite": "documents-markers", "use_profile": False},
    {"suite": "web-regression", "use_profile": True, "preflight": True},
])
def test_invalid_beta_selection_fails_before_artifacts(tmp_path, options):
    with pytest.raises(WebSelectionError):
        run_beta_check(runs_root=tmp_path / "runs", **options)

    assert not (tmp_path / "runs").exists()
