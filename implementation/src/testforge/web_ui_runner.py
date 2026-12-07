"""Run one resolved dashboard selection and verify its terminal artifact."""

import asyncio
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import secrets

from testforge import web_execution
from testforge.reporting import RunStore
from testforge.web_ui_catalog import ResolvedSelection
from testforge.web_ui_store import Project, ProjectStore, RunSnapshot
from testforge.web_ui_readiness import PROFILE_MODES, profile_fingerprint, profile_reason

_EXIT_CODES = {"passed": 0, "failed": 1, "blocked": 2}


class WebRunWorker:
    def __init__(self, store: ProjectStore, runs_root: Path, executor: ThreadPoolExecutor) -> None:
        self.store = store
        self.artifacts = RunStore(runs_root)
        self.executor = executor
        self.profile_key = secrets.token_bytes(32)

    def submit(
        self, project: Project, selection: ResolvedSelection, *, profile_operation: str | None = None,
    ) -> str | None:
        if profile_operation is not None and (
            profile_operation not in PROFILE_MODES or selection.kind != "beta"
        ):
            raise ValueError("Invalid profile operation.")
        suite_sha256 = (
            hashlib.sha256(selection.suite_bytes).hexdigest()
            if selection.suite_bytes is not None
            else None
        )
        if profile_operation is not None:
            suite_sha256 = profile_fingerprint(self.profile_key)
        snapshot = RunSnapshot(
            project,
            selection.suite_id,
            ("Profile login" if profile_operation == "profile-login" else "Profile preflight")
            if profile_operation else selection.title,
            selection.profile_id,
            selection.test_id,
            profile_operation or selection.kind,
            suite_sha256,
        )
        run_dir = self.store.claim_run(snapshot, self.artifacts.create_run)
        if run_dir is None:
            return None
        try:
            self.executor.submit(self._execute, run_dir, selection, snapshot)
        except RuntimeError:
            if self.store.start_run(run_dir.name):
                self.store.finish_run(run_dir.name, "interrupted", "worker_unavailable")
        return run_dir.name

    def _execute(self, run_dir: Path, selection: ResolvedSelection, snapshot: RunSnapshot) -> None:
        if not self.store.start_run(run_dir.name):
            return
        profile_operation = snapshot.mode in PROFILE_MODES
        if profile_operation and snapshot.suite_sha256 != profile_fingerprint(self.profile_key):
            self.store.finish_run(run_dir.name, "interrupted", "worker_error")
            return
        try:
            if profile_operation:
                outcome = web_execution.run_beta_check(
                    login=snapshot.mode == "profile-login",
                    preflight=snapshot.mode == "profile-preflight",
                    use_profile=snapshot.mode == "profile-preflight",
                    run_dir=run_dir,
                )
            elif selection.kind == "beta":
                outcome = web_execution.run_beta_check(
                    suite=selection.beta_suite, use_profile=True, run_dir=run_dir
                )
            else:
                assert selection.profile is not None
                assert selection.suite is not None and selection.suite_bytes is not None
                outcome = web_execution.run_web_suite(
                    selection.profile,
                    selection.suite,
                    suite_bytes=selection.suite_bytes,
                    test_id=selection.test_id,
                    run_dir=run_dir,
                )
        except (Exception, asyncio.CancelledError):
            self.store.finish_run(run_dir.name, "interrupted", "worker_error")
            return

        confirmed = _report_confirms(run_dir, selection, snapshot, outcome)
        reason = None
        if confirmed and profile_operation:
            try:
                report = json.loads(outcome.report_path.read_text(encoding="utf-8"))
                reason = next(
                    (profile_reason(step["code"]) for step in reversed(report["steps"])
                     if step["code"]), None,
                )
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                confirmed = False
        if confirmed:
            self.store.finish_run(run_dir.name, outcome.terminal_status, reason)
        else:
            self.store.finish_run(run_dir.name, "interrupted", "report_unverified")


def _report_confirms(
    run_dir: Path,
    selection: ResolvedSelection,
    snapshot: RunSnapshot,
    outcome: web_execution.RunOutcome,
) -> bool:
    if not isinstance(outcome, web_execution.RunOutcome):
        return False
    filename = "result.json" if selection.kind == "beta" else "suite-result.json"
    path = run_dir / filename
    status = outcome.terminal_status
    if (
        outcome.artifact_id != run_dir.name
        or outcome.report_path != path
        or status not in _EXIT_CODES
        or outcome.exit_code != _EXIT_CODES[status]
    ):
        return False
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return False
    if (
        not isinstance(report, dict)
        or type(report.get("schema_version")) is not int
        or report["schema_version"] != 1
        or report.get("overall_status") != status
    ):
        return False

    if selection.kind == "beta":
        if snapshot.mode in PROFILE_MODES:
            scenario = "web_login" if snapshot.mode == "profile-login" else "web_preflight"
            phases = ["session"]
        else:
            scenario, phases = web_execution.BETA_SUITE_METADATA[selection.beta_suite]
        steps = report.get("steps")
        if report.get("scenario") != scenario or not isinstance(steps, list) or not steps:
            return False
        if any(not _valid_result(step) or not isinstance(step.get("name"), str) for step in steps):
            return False
        if snapshot.mode in PROFILE_MODES and any(
            (step["code"] is not None and profile_reason(step["code"]) is None)
            or (step["status"] == "passed" and step["code"] is not None)
            for step in steps
        ):
            return False
        if status == "passed":
            return [(step["name"], step["status"]) for step in steps] == [
                (phase, "passed") for phase in phases
            ]
        return steps[-1]["status"] == status

    tests = report.get("tests")
    if (
        report.get("suite_id") != snapshot.suite_id
        or report.get("profile") != snapshot.profile_id
        or report.get("suite_sha256") != snapshot.suite_sha256
        or not isinstance(tests, list)
        or len(tests) != len(selection.tests)
    ):
        return False
    statuses = set()
    for row, test in zip(tests, selection.tests, strict=True):
        if not _valid_result(row, allow_skipped=True) or row.get("id") != test.id:
            return False
        steps = row.get("steps")
        if not isinstance(steps, list) or len(steps) > len(test.steps):
            return False
        if any(
            not _valid_result(step) or step.get("index") != index
            for index, step in enumerate(steps, 1)
        ):
            return False
        if row["status"] == "passed" and (
            len(steps) != len(test.steps) or any(step["status"] != "passed" for step in steps)
        ):
            return False
        statuses.add(row["status"])
    if "blocked" in statuses:
        return status == "blocked"
    if "skipped" in statuses:
        return False
    return status == ("failed" if "failed" in statuses else "passed")


def _valid_result(row: object, *, allow_skipped: bool = False) -> bool:
    if not isinstance(row, dict):
        return False
    status = row.get("status")
    duration = row.get("duration_ms")
    return (
        isinstance(status, str)
        and (status in _EXIT_CODES or (allow_skipped and status == "skipped"))
        and type(duration) is int
        and duration >= 0
        and "code" in row
        and (row["code"] is None or isinstance(row["code"], str))
    )
