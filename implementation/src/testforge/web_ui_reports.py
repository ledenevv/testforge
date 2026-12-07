"""Allowlisted read models for the known Web run artifacts."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from testforge.reporting.agent_actions import _ACTIONS, _CODES
from testforge.web_execution import BETA_SUITE_METADATA
from testforge.web_ui_store import RunRecord

_ARTIFACT_ID = re.compile(r"run-\d{8}-\d{6}(?:-\d+)?\Z")
_TEST_ID = re.compile(r"[a-z0-9_-]+\Z")
_RUN_STATUSES = frozenset({"queued", "running", "passed", "failed", "blocked", "interrupted"})
_REPORT_STATUSES = frozenset({"passed", "failed", "blocked"})
_TEST_STATUSES = _REPORT_STATUSES | {"skipped"}
_ACTION_STATUSES = frozenset({"passed", "failed", "timeout", "cancelled", "blocked"})
_SAFE_REASONS = frozenset({"process_interrupted", "worker_unavailable", "worker_error", "report_unverified"})
_MAX_ARTIFACT_BYTES = 1_048_576


@dataclass(frozen=True)
class RunStep:
    label: str
    status: str
    duration_ms: int
    code: str | None


@dataclass(frozen=True)
class RunAction:
    test_id: str | None
    step: int | None
    action_type: str
    status: str
    duration_ms: int
    code: str | None


@dataclass(frozen=True)
class RunDetails:
    duration_ms: int | None
    reason: str | None
    report_status: str | None
    report_error: str | None
    steps: tuple[RunStep, ...]
    actions: tuple[RunAction, ...]
    journal_error: str | None


def build_run_details(run: RunRecord, runs_root: Path) -> RunDetails:
    duration = run_duration_ms(run)
    reason = safe_reason(run.reason)
    if run.status in {"queued", "running"}:
        return RunDetails(duration, reason, None, None, (), (), None)

    artifact = _artifact_directory(runs_root, run.artifact_id)
    if artifact is None:
        return RunDetails(duration, reason, None, "artifact_unavailable", (), (), None)
    report_status, steps, report_error = _read_report(run, artifact)
    actions, journal_error = _read_actions(run, artifact)
    return RunDetails(
        duration, reason, report_status, report_error, tuple(steps), tuple(actions), journal_error
    )


def _artifact_directory(runs_root: Path, artifact_id: str) -> Path | None:
    if not isinstance(artifact_id, str) or not _ARTIFACT_ID.fullmatch(artifact_id):
        return None
    try:
        root = Path(runs_root).resolve(strict=True)
        artifact = (root / artifact_id).resolve(strict=True)
        if artifact.parent != root or not artifact.is_dir():
            return None
        return artifact
    except OSError:
        return None


def _read_known_file(artifact: Path, filename: str) -> tuple[bytes | None, str | None]:
    path = artifact / filename
    try:
        resolved = path.resolve(strict=True)
        if resolved.parent != artifact or not resolved.is_file():
            return None, "artifact_unavailable"
        if resolved.stat().st_size > _MAX_ARTIFACT_BYTES:
            return None, "artifact_too_large"
        return resolved.read_bytes(), None
    except FileNotFoundError:
        return None, "report_missing" if filename != "agent-actions.jsonl" else "journal_missing"
    except OSError:
        return None, "artifact_unavailable"


def _read_report(run: RunRecord, artifact: Path) -> tuple[str | None, list[RunStep], str | None]:
    if run.status not in _RUN_STATUSES:
        return None, [], "run_status_invalid"
    filename = {"beta": "result.json", "yaml": "suite-result.json"}.get(run.snapshot.mode)
    if filename is None:
        return None, [], "report_kind_unknown"
    content, error = _read_known_file(artifact, filename)
    if error:
        return None, [], error
    if content is None:
        return None, [], "artifact_unavailable"
    try:
        report = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None, [], "report_invalid"
    if not isinstance(report, dict) or type(report.get("schema_version")) is not int or report["schema_version"] != 1:
        return None, [], "report_invalid"
    if not isinstance(report.get("overall_status"), str) or report["overall_status"] not in _REPORT_STATUSES:
        return None, [], "report_invalid"
    if report["overall_status"] != run.status:
        return None, [], "report_status_mismatch"
    if run.snapshot.mode == "beta":
        steps = _beta_steps(run, report)
    else:
        steps = _suite_steps(run, report)
    return (report["overall_status"], steps, None) if steps is not None else (None, [], "report_invalid")


def _beta_steps(run: RunRecord, report: dict) -> list[RunStep] | None:
    suite_id = run.snapshot.suite_id
    if suite_id == "w7-smoke":
        beta_id = None
    elif suite_id in {"documents-markers", "web-regression"}:
        beta_id = suite_id
    else:
        return None
    scenario, phases = BETA_SUITE_METADATA[beta_id]
    rows = report.get("steps")
    if report.get("scenario") != scenario or not isinstance(rows, list) or not rows:
        return None
    steps = []
    previous = -1
    beta_run_seen = False
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            return None
        label = row["name"]
        if label == "environment":
            if index != 0:
                return None
        elif label == "beta_run":
            if beta_run_seen or index != len(rows) - 1:
                return None
            beta_run_seen = True
        elif label in phases:
            position = phases.index(label)
            if position <= previous or beta_run_seen:
                return None
            previous = position
        else:
            return None
        step = _step(label, row, "status", "duration_ms", "code", _REPORT_STATUSES)
        if step is None:
            return None
        steps.append(step)
    if report["overall_status"] == "passed":
        if [step.label for step in steps] != phases or any(
            step.status != "passed" for step in steps
        ):
            return None
    elif steps[-1].status != report["overall_status"]:
        return None
    return steps


def _suite_steps(run: RunRecord, report: dict) -> list[RunStep] | None:
    snapshot = run.snapshot
    if (
        report.get("suite_id") != snapshot.suite_id
        or report.get("profile") != snapshot.profile_id
        or report.get("suite_sha256") != snapshot.suite_sha256
    ):
        return None
    rows = report.get("tests")
    if not isinstance(rows, list) or not rows:
        return None
    steps: list[RunStep] = []
    test_ids = []
    test_statuses = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        test_id = row.get("id")
        if not isinstance(test_id, str) or not _TEST_ID.fullmatch(test_id):
            return None
        test_ids.append(test_id)
        test_step = _step(test_id, row, "status", "duration_ms", "code", _TEST_STATUSES)
        if test_step is None:
            return None
        test_statuses.append(test_step.status)
        steps.append(test_step)
        detail_rows = row.get("steps")
        if not isinstance(detail_rows, list):
            return None
        for expected_index, detail in enumerate(detail_rows, 1):
            if not isinstance(detail, dict) or detail.get("index") != expected_index:
                return None
            detail_step = _step(
                f"{test_id} · step {expected_index}", detail,
                "status", "duration_ms", "code", _REPORT_STATUSES,
            )
            if detail_step is None:
                return None
            if test_step.status == "passed" and detail_step.status != "passed":
                return None
            steps.append(detail_step)
    if snapshot.test_id is not None and test_ids != [snapshot.test_id]:
        return None
    if "blocked" in test_statuses:
        derived_status = "blocked"
    elif "skipped" in test_statuses:
        return None
    elif "failed" in test_statuses:
        derived_status = "failed"
    else:
        derived_status = "passed"
    if report["overall_status"] != derived_status:
        return None
    return steps


def _step(
    label: str,
    row: dict,
    status_key: str,
    duration_key: str,
    code_key: str,
    statuses: frozenset[str],
) -> RunStep | None:
    status = row.get(status_key)
    duration = row.get(duration_key)
    code = row.get(code_key)
    if (
        not isinstance(label, str)
        or not isinstance(status, str)
        or status not in statuses
        or type(duration) is not int
        or duration < 0
        or (code is not None and (not isinstance(code, str) or code not in _CODES))
    ):
        return None
    return RunStep(label, status, duration, code)


def _read_actions(run: RunRecord, artifact: Path) -> tuple[list[RunAction], str | None]:
    content, error = _read_known_file(artifact, "agent-actions.jsonl")
    if error:
        return [], error
    if content is None:
        return [], "artifact_unavailable"
    pending: dict[tuple[object, ...], list[dict]] = defaultdict(list)
    completed: list[RunAction] = []
    try:
        records = [json.loads(line) for line in content.decode("utf-8").splitlines() if line]
    except (UnicodeDecodeError, ValueError, RecursionError):
        return [], "journal_invalid"
    previous_sequence = 0
    for record in records:
        action_type = record.get("action_type") if isinstance(record, dict) else None
        if not isinstance(record, dict):
            return [], "journal_invalid"
        sequence = record.get("sequence")
        if (
            type(record.get("schema_version")) is not int
            or record.get("schema_version") != 1
            or record.get("run_id") != run.artifact_id
            or record.get("target_type") != "web"
            or type(sequence) is not int
            or sequence <= previous_sequence
            or not isinstance(action_type, str)
            or action_type not in _ACTIONS
        ):
            return [], "journal_invalid"
        previous_sequence = sequence
        test_id = record.get("test_id")
        if test_id is not None and (
            not isinstance(test_id, str) or not _TEST_ID.fullmatch(test_id)
        ):
            return [], "journal_invalid"
        step = record.get("step")
        attempt = record.get("attempt")
        if (step is not None and (type(step) is not int or step < 1)) or (
            attempt is not None and (type(attempt) is not int or attempt < 1)
        ):
            return [], "journal_invalid"
        key = (test_id, step, action_type, attempt)
        if record.get("status") == "started":
            pending[key].append(record)
            continue
        status = record.get("status")
        duration = record.get("duration_ms")
        code = record.get("error_code")
        if (
            not isinstance(status, str) or status not in _ACTION_STATUSES
            or type(duration) is not int or duration < 0
            or (code is not None and (not isinstance(code, str) or code not in _CODES))
        ):
            return [], "journal_invalid"
        if not pending[key]:
            continue
        pending[key].pop()
        completed.append(RunAction(test_id, step, action_type, status, duration, code))
    return completed, None


def run_duration_ms(run: RunRecord) -> int | None:
    start_text = run.started_at or run.created_at
    end_text = run.finished_at
    if not isinstance(start_text, str) or (end_text is not None and not isinstance(end_text, str)):
        return None
    try:
        start = datetime.fromisoformat(start_text.replace("Z", "+00:00"))
        end = (
            datetime.fromisoformat(end_text.replace("Z", "+00:00"))
            if end_text else datetime.now(UTC)
        )
        return max(0, int((end - start).total_seconds() * 1000))
    except (ValueError, TypeError):
        return None


def safe_reason(reason: object) -> str | None:
    if isinstance(reason, str) and (reason in _SAFE_REASONS or reason in _CODES):
        return reason
    return None
