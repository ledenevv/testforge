"""Local history and report views use only stored records and known artifacts."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from testforge.web_ui import UI_ORIGIN, create_app
from testforge.web_ui_store import ProjectStore, RunSnapshot


@pytest.fixture
def history(tmp_path: Path):
    data_dir = tmp_path / "ui-data"
    workspace = tmp_path / "workspace"
    runs_root = workspace / "runs" / "web"
    runs_root.mkdir(parents=True)
    store = ProjectStore(data_dir)
    project = store.create("Ask Toby", "https://example.test/hidden-path")

    def add_run(
        artifact_id: str,
        *,
        mode: str,
        suite_id: str,
        status: str,
        reason: str | None = None,
        test_id: str | None = None,
        suite_sha256: str | None = None,
    ) -> Path:
        snapshot = RunSnapshot(
            project,
            suite_id,
            "Approved test suite",
            "demo",
            test_id,
            mode,
            suite_sha256,
        )
        artifact = runs_root / artifact_id

        def create_artifact() -> Path:
            artifact.mkdir()
            return artifact

        assert store.claim_run(snapshot, create_artifact) == artifact
        assert store.start_run(artifact_id)
        store.finish_run(artifact_id, status, reason)
        return artifact

    return data_dir, workspace, project, add_run


def test_project_history_lists_snapshotted_runs_without_exposing_project_url(history):
    data_dir, workspace, project, add_run = history
    artifact = add_run(
        "run-20261207-120000", mode="yaml", suite_id="demo-search", status="passed"
    )
    with closing(sqlite3.connect(data_dir / "testforge.sqlite3")) as connection, connection:
        connection.execute(
            "UPDATE runs SET created_at = ?, started_at = ?, finished_at = ? WHERE artifact_id = ?",
            (
                "2026-12-07T11:59:50.000Z",
                "2026-12-07T12:00:00.000Z",
                "2026-12-07T12:00:01.234Z",
                artifact.name,
            ),
        )
    store = ProjectStore(data_dir)
    store.rename(project.id, "Renamed project")

    with TestClient(create_app(data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/projects/{project.id}")
        detail = client.get(f"/runs/{artifact.name}")

    assert response.status_code == 200
    assert 'href="http://127.0.0.1:8766/runs/run-20261207-120000"' in response.text
    assert "Approved test suite" in response.text
    assert "passed" in response.text
    assert "1234 ms" in response.text
    assert "hidden-path" not in detail.text
    assert artifact.is_dir()


def test_generic_detail_projects_only_safe_report_and_paired_journal_fields(history):
    _data_dir, workspace, _project, add_run = history
    digest = "a" * 64
    artifact = add_run(
        "run-20261207-120001",
        mode="yaml",
        suite_id="demo-search",
        status="failed",
        test_id="search-is-visible",
        suite_sha256=digest,
    )
    (artifact / "suite-result.json").write_text(json.dumps({
        "schema_version": 1,
        "suite_id": "demo-search",
        "suite_sha256": digest,
        "profile": "demo",
        "overall_status": "failed",
        "tests": [{
            "id": "search-is-visible",
            "status": "failed",
            "duration_ms": 42,
            "code": "ASSERTION_FAILED",
            "steps": [
                {"index": 1, "status": "passed", "duration_ms": 12, "code": None},
                {"index": 2, "status": "failed", "duration_ms": 30, "code": "ASSERTION_FAILED"},
            ],
            "notes": "SECRET_REPORT_TEXT",
            "url": "https://private.example.test/secret",
        }],
        "trace": "SECRET_TRACE",
    }), encoding="utf-8")
    (artifact / "agent-actions.jsonl").write_text("\n".join([
        json.dumps({
            "schema_version": 1, "run_id": artifact.name, "target_type": "web",
            "sequence": 90, "timestamp_utc": "2026-12-07T12:00:00Z",
            "test_id": "search-is-visible", "step": 2, "action_type": "assert_text",
            "status": "started", "secret": "SECRET_JOURNAL_TEXT",
        }),
        json.dumps({
            "schema_version": 1, "run_id": artifact.name, "target_type": "web",
            "sequence": 100, "timestamp_utc": "2026-12-07T12:00:01Z",
            "test_id": "search-is-visible", "step": 2, "action_type": "assert_text",
            "status": "failed", "duration_ms": 30, "error_code": "ASSERTION_FAILED",
            "url": "https://private.example.test/secret",
        }),
    ]) + "\n", encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert response.status_code == 200
    assert "failed" in response.text
    assert "ASSERTION_FAILED" in response.text
    assert "search-is-visible" in response.text
    assert "42 ms" in response.text
    assert "step 1" in response.text and "step 2" in response.text
    assert "assert_text" in response.text
    assert "30 ms" in response.text
    assert "SECRET_REPORT_TEXT" not in response.text
    assert "SECRET_JOURNAL_TEXT" not in response.text
    assert "SECRET_TRACE" not in response.text
    assert "private.example.test" not in response.text


def test_beta_detail_shows_known_phase_results_and_safe_code(history):
    _data_dir, workspace, _project, add_run = history
    artifact = add_run(
        "run-20261207-120002",
        mode="beta",
        suite_id="web-regression",
        status="blocked",
    )
    (artifact / "result.json").write_text(json.dumps({
        "schema_version": 1,
        "scenario": "web_regression",
        "overall_status": "blocked",
        "steps": [
            {"name": "session", "status": "passed", "duration_ms": 10, "code": None},
            {"name": "family", "status": "blocked", "duration_ms": 0,
             "code": "REGRESSION_FAMILY_UNAVAILABLE", "detail": "SECRET_BETA_DETAIL"},
        ],
    }), encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert response.status_code == 200
    assert "blocked" in response.text
    assert "session" in response.text and "family" in response.text
    assert "REGRESSION_FAMILY_UNAVAILABLE" in response.text
    assert "SECRET_BETA_DETAIL" not in response.text


@pytest.mark.parametrize("contents,expected_reason", [
    (None, "report_missing"),
    ("{", "report_invalid"),
])
def test_unavailable_report_keeps_terminal_detail_available(history, contents, expected_reason):
    _data_dir, workspace, _project, add_run = history
    artifact = add_run(
        "run-20261207-120003",
        mode="yaml",
        suite_id="demo-search",
        status="interrupted",
        reason="report_unverified",
        suite_sha256="b" * 64,
    )
    if contents is not None:
        (artifact / "suite-result.json").write_text(contents, encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert response.status_code == 200
    assert "interrupted" in response.text
    assert "Report unavailable" in response.text
    assert expected_reason in response.text


def test_invalid_artifact_id_does_not_resolve_outside_runs_root(history):
    data_dir, workspace, _project, _add_run = history
    outside = workspace / "outside"
    outside.mkdir()
    (outside / "suite-result.json").write_text("SECRET_OUTSIDE", encoding="utf-8")

    with TestClient(create_app(data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get("/runs/..%2Foutside")

    assert response.status_code == 404
    assert "SECRET_OUTSIDE" not in response.text


def test_artifact_directory_symlink_cannot_escape_runs_root(history):
    data_dir, workspace, project, _add_run = history
    runs_root = workspace / "runs" / "web"
    outside = workspace / "outside"
    outside.mkdir()
    (outside / "suite-result.json").write_text("SECRET_OUTSIDE", encoding="utf-8")
    artifact_id = "run-20261207-120013"
    artifact = runs_root / artifact_id
    try:
        artifact.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        if os.name == "nt" and getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows symlink privilege is unavailable")
        raise

    store = ProjectStore(data_dir)
    snapshot = RunSnapshot(
        project, "demo-search", "Approved test suite", "demo", None, "yaml", "a" * 64
    )
    assert store.claim_run(snapshot, lambda: artifact) == artifact
    assert store.start_run(artifact_id)
    store.finish_run(artifact_id, "passed")

    with TestClient(create_app(data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact_id}")

    assert response.status_code == 200
    assert "Report unavailable: artifact_unavailable" in response.text
    assert "SECRET_OUTSIDE" not in response.text


@pytest.mark.parametrize("bad_status", [[], {}])
def test_unhashable_test_status_makes_report_unavailable_not_server_error(history, bad_status):
    _data_dir, workspace, _project, add_run = history
    digest = "c" * 64
    artifact = add_run(
        "run-20261207-120004",
        mode="yaml",
        suite_id="demo-search",
        status="failed",
        suite_sha256=digest,
    )
    (artifact / "suite-result.json").write_text(json.dumps({
        "schema_version": 1,
        "suite_id": "demo-search",
        "suite_sha256": digest,
        "profile": "demo",
        "overall_status": "failed",
        "tests": [{"id": "case", "status": bad_status, "duration_ms": 1,
                   "code": None, "steps": []}],
    }), encoding="utf-8")

    with TestClient(
        create_app(_data_dir, workspace_root=workspace),
        base_url=UI_ORIGIN,
        raise_server_exceptions=False,
    ) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert response.status_code == 200
    assert "Report unavailable: report_invalid" in response.text


@pytest.mark.parametrize("sequences", [(8, 7), (None, 9), (9, 9)])
def test_invalid_journal_sequence_degrades_journal_but_keeps_report(history, sequences):
    _data_dir, workspace, _project, add_run = history
    digest = "d" * 64
    artifact = add_run(
        "run-20261207-120005",
        mode="yaml",
        suite_id="demo-search",
        status="failed",
        suite_sha256=digest,
    )
    (artifact / "suite-result.json").write_text(json.dumps({
        "schema_version": 1,
        "suite_id": "demo-search",
        "suite_sha256": digest,
        "profile": "demo",
        "overall_status": "failed",
        "tests": [{"id": "case", "status": "failed", "duration_ms": 1,
                   "code": None, "steps": []}],
    }), encoding="utf-8")
    records = [
        {"schema_version": 1, "run_id": artifact.name, "target_type": "web",
         "sequence": sequences[0], "test_id": "case", "step": 1, "action_type": "click",
         "status": "started"},
        {"schema_version": 1, "run_id": artifact.name, "target_type": "web",
         "sequence": sequences[1], "test_id": "case", "step": 1, "action_type": "click",
         "status": "passed", "duration_ms": 1},
    ]
    (artifact / "agent-actions.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n", encoding="utf-8"
    )

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert response.status_code == 200
    assert "Verified report status: failed" in response.text
    assert "Action journal unavailable: journal_invalid" in response.text
    assert "click" not in response.text


def test_generic_detail_rejects_passed_summary_with_failed_test(history):
    _data_dir, workspace, _project, add_run = history
    digest = "e" * 64
    artifact = add_run(
        "run-20261207-120006",
        mode="yaml",
        suite_id="demo-search",
        status="passed",
        suite_sha256=digest,
    )
    (artifact / "suite-result.json").write_text(json.dumps({
        "schema_version": 1,
        "suite_id": "demo-search",
        "suite_sha256": digest,
        "profile": "demo",
        "overall_status": "passed",
        "tests": [{"id": "case", "status": "failed", "duration_ms": 1,
                   "code": "ASSERTION_FAILED", "steps": []}],
    }), encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert "Report unavailable: report_invalid" in response.text


@pytest.mark.parametrize(("overall", "test_status"), [
    ("passed", "blocked"), ("failed", "passed"), ("blocked", "passed"),
    ("failed", "skipped"),
])
def test_generic_detail_rejects_overall_status_that_disagrees_with_tests(
    history, overall, test_status
):
    _data_dir, workspace, _project, add_run = history
    digest = "1" * 64
    artifact = add_run(
        "run-20261207-120009",
        mode="yaml",
        suite_id="demo-search",
        status=overall,
        suite_sha256=digest,
    )
    (artifact / "suite-result.json").write_text(json.dumps({
        "schema_version": 1,
        "suite_id": "demo-search",
        "suite_sha256": digest,
        "profile": "demo",
        "overall_status": overall,
        "tests": [{"id": "case", "status": test_status, "duration_ms": 1,
                   "code": None, "steps": []}],
    }), encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert "Report unavailable: report_invalid" in response.text


def test_generic_blocked_aggregate_allows_failed_and_skipped_tests(history):
    _data_dir, workspace, _project, add_run = history
    digest = "3" * 64
    artifact = add_run(
        "run-20261207-120012",
        mode="yaml",
        suite_id="demo-search",
        status="blocked",
        suite_sha256=digest,
    )
    statuses = ["passed", "failed", "blocked", "skipped"]
    (artifact / "suite-result.json").write_text(json.dumps({
        "schema_version": 1,
        "suite_id": "demo-search",
        "suite_sha256": digest,
        "profile": "demo",
        "overall_status": "blocked",
        "tests": [
            {"id": f"case-{index}", "status": status, "duration_ms": 1,
             "code": None, "steps": []}
            for index, status in enumerate(statuses)
        ],
    }), encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert "Verified report status: blocked" in response.text
    assert "skipped" in response.text


def test_generic_passed_test_cannot_contain_failed_or_blocked_steps(history):
    _data_dir, workspace, _project, add_run = history
    digest = "2" * 64
    artifact = add_run(
        "run-20261207-120010",
        mode="yaml",
        suite_id="demo-search",
        status="failed",
        suite_sha256=digest,
    )
    (artifact / "suite-result.json").write_text(json.dumps({
        "schema_version": 1,
        "suite_id": "demo-search",
        "suite_sha256": digest,
        "profile": "demo",
        "overall_status": "failed",
        "tests": [{
            "id": "case",
            "status": "passed",
            "duration_ms": 2,
            "code": None,
            "steps": [{"index": 1, "status": "failed", "duration_ms": 1,
                       "code": "ASSERTION_FAILED"}],
        }, {"id": "other", "status": "failed", "duration_ms": 1,
            "code": "ASSERTION_FAILED", "steps": []}],
    }), encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert "Report unavailable: report_invalid" in response.text


def test_beta_passed_detail_requires_all_known_phases(history):
    _data_dir, workspace, _project, add_run = history
    artifact = add_run(
        "run-20261207-120007",
        mode="beta",
        suite_id="web-regression",
        status="passed",
    )
    (artifact / "result.json").write_text(json.dumps({
        "schema_version": 1,
        "scenario": "web_regression",
        "overall_status": "passed",
        "steps": [{"name": "session", "status": "passed", "duration_ms": 1, "code": None}],
    }), encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert "Report unavailable: report_invalid" in response.text


def test_beta_failed_detail_requires_last_step_to_carry_failure(history):
    _data_dir, workspace, _project, add_run = history
    artifact = add_run(
        "run-20261207-120011",
        mode="beta",
        suite_id="web-regression",
        status="failed",
    )
    (artifact / "result.json").write_text(json.dumps({
        "schema_version": 1,
        "scenario": "web_regression",
        "overall_status": "failed",
        "steps": [{"name": "session", "status": "passed", "duration_ms": 1, "code": None}],
    }), encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert "Report unavailable: report_invalid" in response.text


def test_generic_report_accepts_catalog_test_id_without_an_arbitrary_length_cap(history):
    _data_dir, workspace, _project, add_run = history
    test_id = "a" * 129
    digest = "f" * 64
    artifact = add_run(
        "run-20261207-120008",
        mode="yaml",
        suite_id="demo-search",
        status="passed",
        test_id=test_id,
        suite_sha256=digest,
    )
    (artifact / "suite-result.json").write_text(json.dumps({
        "schema_version": 1,
        "suite_id": "demo-search",
        "suite_sha256": digest,
        "profile": "demo",
        "overall_status": "passed",
        "tests": [{"id": test_id, "status": "passed", "duration_ms": 1,
                   "code": None, "steps": []}],
    }), encoding="utf-8")

    with TestClient(create_app(_data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        response = client.get(f"/runs/{artifact.name}")

    assert "Verified report status: passed" in response.text
    assert test_id in response.text
