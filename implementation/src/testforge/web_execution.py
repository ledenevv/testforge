"""Shared execution service for saved WebSuites and the fixed beta check."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from testforge.reporting import RunStore
from testforge.reporting.agent_actions import AgentActionJournal
from testforge.web_suites.models import WebSuite
from testforge.web_suites.profiles import WebProfile


BETA_SUITE_METADATA = {
    None: ("web_upload_review_chat", ["session", "upload", "review", "chat"]),
    "documents-markers": ("web_documents_markers", ["session", "upload", "review", "archive", "markers"]),
    "web-regression": ("web_regression", ["session", "chat_history", "family", "profile_memory"]),
}
_SUITES = {key: value for key, value in BETA_SUITE_METADATA.items() if key is not None}
_KNOWN_CODES = {
    "missing_session_cookie", "missing_expected_account_id", "MISSING_CREDENTIALS",
    "ACCOUNT_IN_USE", "ACCOUNT_LOCK_UNAVAILABLE", "TEST_ACCOUNT_ID_REQUIRED",
    "TEST_ACCOUNT_ID_INVALID", "PLAYWRIGHT_UNAVAILABLE", "BROWSER_SETUP_FAILED",
    "PROFILE_UNAVAILABLE", "PROFILE_MISSING", "LOGIN_WINDOW_CLOSED", "LOGIN_TIMEOUT",
    "RATE_LIMITED", "SESSION_UNAUTHORIZED", "SESSION_UNAVAILABLE", "SESSION_INVALID",
    "SESSION_INACTIVE", "ACCOUNT_MISMATCH", "REVIEW_ROUTE_INVALID", "ORIGIN_BLOCKED",
    "CHAT_SUBMISSION_FAILED", "CHAT_REPLY_ID_MISSING", "CHAT_REPLY_INVALID",
    "CHAT_REPLY_UNAVAILABLE", "CHAT_REPLY_FAILED", "CHAT_REPLY_TIMEOUT",
    "ALT_ANSWER_INVALID", "DISCLAIMER_MISSING", "ARCHIVE_FAILED", "MARKERS_FAILED",
    "CHAT_HISTORY_FAILED", "FAMILY_FAILED", "PROFILE_MEMORY_FAILED",
    "REGRESSION_FAMILY_UNAVAILABLE", "UPLOAD_RESPONSE_INVALID", "REVIEW_IDENTITY_MISMATCH",
    "UNSUPPORTED_SUITE", "SESSION_FAILED", "UPLOAD_FAILED", "REVIEW_FAILED", "CHAT_FAILED",
    "unexpected_error", "check_failed", "incomplete_run",
}
_KNOWN_STEPS = {"environment", "beta_run", "session", "upload", "review", "chat"}
_KNOWN_STEPS.update(*(set(phases) for _, phases in _SUITES.values()))
_CHROMIUM_CODES = {
    "PLAYWRIGHT_UNAVAILABLE", "PLAYWRIGHT_VERSION_UNSUPPORTED", "BROWSER_SETUP_FAILED"
}
Notify = Callable[[str, object], None]


class WebSelectionError(ValueError):
    """The requested fixed web execution is not an allowed selection."""


@dataclass(frozen=True)
class RunOutcome:
    exit_code: int
    terminal_status: str
    report_path: Path
    artifact_id: str
    needs_chromium: bool = False


def _emit(notify: Notify | None, kind: str, detail: object) -> None:
    if notify is not None:
        notify(kind, detail)


def run_web_suite(
    profile: WebProfile,
    suite: WebSuite,
    *,
    suite_bytes: bytes,
    test_id: str | None = None,
    runs_root: Path = Path("runs") / "web",
    run_dir: Path | None = None,
    notify: Notify | None = None,
) -> RunOutcome:
    """Run a validated suite once and write the existing suite result artifact."""
    selected = suite.tests
    if test_id is not None:
        selected = [item for item in suite.tests if item.id == test_id]
        if not selected:
            raise WebSelectionError(f"Unknown test ID: {test_id}")

    from testforge.web_suites.results import write_suite_result
    from testforge.web_suites.runner import run_tests

    if run_dir is None:
        run_dir = RunStore(runs_root).create_run()
    journal = AgentActionJournal(run_dir, "web", warn=lambda message: _emit(notify, "warning", message))
    run_span = journal.start("run", test_id=suite.id)
    if journal.available:
        _emit(notify, "journal", journal.path)
    try:
        results = asyncio.run(run_tests(profile, selected, journal=journal))
    except (KeyboardInterrupt, asyncio.CancelledError):
        run_span.finish("cancelled", error_code="CANCELLED")
        raise
    except TimeoutError:
        run_span.finish("timeout", error_code="TIMEOUT")
        raise
    except Exception:
        run_span.finish("failed", error_code="UNEXPECTED_ERROR")
        raise
    statuses = {result["status"] for result in results}
    overall = "blocked" if "blocked" in statuses else "failed" if "failed" in statuses else "passed"
    report = {
        "schema_version": 1,
        "suite_id": suite.id,
        "suite_sha256": hashlib.sha256(suite_bytes).hexdigest(),
        "profile": profile.id,
        "overall_status": overall,
        "tests": results,
    }
    error_code = next(
        (result["code"] for result in results
         if result["status"] == overall and result["code"]),
        None,
    )
    run_span.finish(overall, error_code=error_code)
    report_path = write_suite_result(run_dir, report)
    return RunOutcome(
        {"passed": 0, "failed": 1, "blocked": 2}[overall],
        overall,
        report_path,
        run_dir.name,
        any(result["code"] in _CHROMIUM_CODES for result in results),
    )


def _validate_beta_selection(
    suite: str | None, use_profile: bool, preflight: bool, login: bool,
) -> None:
    if login and (preflight or use_profile):
        raise WebSelectionError("Use --login alone, or --preflight --use-profile for preflight.")
    if suite is not None:
        if suite not in _SUITES:
            raise WebSelectionError("Unsupported suite. Supported suites: documents-markers, web-regression.")
        if not use_profile or login or preflight:
            raise WebSelectionError("--suite requires --use-profile and cannot be combined with --login or --preflight.")


def run_beta_check(
    *,
    suite: str | None = None,
    use_profile: bool = False,
    preflight: bool = False,
    login: bool = False,
    runs_root: Path = Path("runs") / "web",
    run_dir: Path | None = None,
    notify: Notify | None = None,
) -> RunOutcome:
    """Run the existing fixed beta check and write its v1 result artifact."""
    _validate_beta_selection(suite, use_profile, preflight, login)

    if run_dir is None:
        run_dir = RunStore(runs_root).create_run()
    steps: list[dict[str, Any]] = []
    report_path = run_dir / "result.json"
    journal = AgentActionJournal(run_dir, "web", warn=lambda message: _emit(notify, "warning", message))
    run_span = journal.start("run", test_id="web-beta")
    if journal.available:
        _emit(notify, "journal", journal.path)

    def record(name: str, status: str, duration_ms: int, code: str | None = None) -> None:
        safe_name = name if name in _KNOWN_STEPS else "beta_run"
        safe_status = status if status in {"passed", "failed", "blocked"} else "failed"
        steps.append({
            "name": safe_name,
            "status": safe_status,
            "duration_ms": max(0, int(duration_ms)),
            "code": code if code in _KNOWN_CODES else "check_failed" if code else None,
        })

    cookie = os.getenv("E2E_SESSION_COOKIE")
    account_id = os.getenv("E2E_EXPECTED_ACCOUNT_ID")
    missing = []
    profile_mode = login or use_profile
    if not profile_mode and not cookie:
        missing.append("missing_session_cookie")
    if not account_id:
        missing.append("missing_expected_account_id")

    exit_code = 0
    overall = "passed"
    if missing:
        for code in missing:
            record("environment", "blocked", 0, code)
        overall, exit_code = "blocked", 2
    else:
        try:
            from testforge.web_beta import BetaRunError, run_beta, run_beta_profile
        except Exception:
            overall, exit_code = "failed", 1
            record("beta_run", "failed", 0, "unexpected_error")
        else:
            try:
                if login:
                    _emit(notify, "login_start", None)
                try:
                    if profile_mode:
                        options = {
                            "expected_account_id": account_id,
                            "login": login,
                            "record": record,
                            "journal": journal,
                        }
                        if use_profile and not preflight:
                            options["smoke"] = True
                        if suite is not None:
                            options["suite"] = suite
                        profile_run = run_beta_profile(**options)
                    else:
                        profile_run = run_beta(
                            cookie=cookie,
                            expected_account_id=account_id,
                            preflight=preflight,
                            record=record,
                            journal=journal,
                        )
                    asyncio.run(profile_run)
                except (KeyboardInterrupt, asyncio.CancelledError):
                    run_span.finish("cancelled", error_code="CANCELLED")
                    raise
            except BetaRunError as exc:
                overall = "blocked" if exc.blocked else "failed"
                if exc.code in {
                    "ACCOUNT_IN_USE", "ACCOUNT_LOCK_UNAVAILABLE",
                    "TEST_ACCOUNT_ID_REQUIRED", "TEST_ACCOUNT_ID_INVALID",
                }:
                    _emit(notify, "account_blocked", exc.code)
                if not steps or steps[-1]["status"] != overall:
                    record("beta_run", overall, 0, exc.code)
                exit_code = 2 if exc.blocked else 1
                if use_profile and exc.code in {"PROFILE_MISSING", "SESSION_UNAUTHORIZED", "SESSION_INACTIVE"}:
                    _emit(notify, "profile_sign_in", None)
            except Exception:
                overall, exit_code = "failed", 1
                record("beta_run", "failed", 0, "unexpected_error")
            else:
                required = (
                    ["session"] if preflight or login else BETA_SUITE_METADATA[suite][1]
                )
                if [(step["name"], step["status"]) for step in steps] != [
                    (name, "passed") for name in required
                ]:
                    overall, exit_code = "failed", 1
                    record("beta_run", "failed", 0, "incomplete_run")

    report = {
        "schema_version": 1,
        "scenario": (
            "web_login" if login else "web_preflight" if preflight else {
                key: metadata[0] for key, metadata in _SUITES.items()
            }.get(suite, "web_upload_review_chat")
        ),
        "overall_status": overall,
        "steps": steps,
    }
    error_code = next((step["code"] for step in reversed(steps) if step["code"]), None)
    error_code = {
        "missing_session_cookie": "MISSING_SESSION_COOKIE",
        "missing_expected_account_id": "MISSING_EXPECTED_ACCOUNT_ID",
    }.get(error_code, error_code)
    run_span.finish("blocked" if overall == "blocked" else overall, error_code=error_code)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return RunOutcome(exit_code, overall, report_path, run_dir.name)
