"""Append-only, sanitized action journal for external agent calls."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable, Iterator, Literal

JOURNAL_FILE = "agent-actions.jsonl"
_ACTIONS = frozenset(
    "run test goto click fill assert_visible assert_text assert_url check_session "
    "select_file send_message send_document wait wait_response validate_response "
    "verify_state expect_response browser_navigate browser_snapshot scenario_step poll_reply "
    "check_answer assert_disclaimer read_text assert_status wait_for_url wait_for action".split()
)
_CODES = frozenset(
    "CANCELLED TIMEOUT ASSERTION_FAILED UNEXPECTED_ERROR STEP_FAILED "
    "SCENARIO_TIMEOUT VALIDATION_FAILED LOGIN_TIMEOUT MISSING_SESSION_COOKIE "
    "MISSING_EXPECTED_ACCOUNT_ID MISSING_CREDENTIALS PLAYWRIGHT_UNAVAILABLE "
    "BROWSER_SETUP_FAILED PROFILE_UNAVAILABLE PROFILE_MISSING LOGIN_WINDOW_CLOSED "
    "RATE_LIMITED SESSION_UNAUTHORIZED SESSION_UNAVAILABLE SESSION_INVALID SESSION_INACTIVE "
    "ACCOUNT_IN_USE ACCOUNT_LOCK_UNAVAILABLE TEST_ACCOUNT_ID_REQUIRED TEST_ACCOUNT_ID_INVALID ACCOUNT_MISMATCH TELEGRAM_ACCOUNT_MISMATCH TELEGRAM_ACCOUNT_UNVERIFIED REVIEW_ROUTE_INVALID ORIGIN_BLOCKED CHAT_SUBMISSION_FAILED "
    "CHAT_REPLY_ID_MISSING CHAT_REPLY_INVALID CHAT_REPLY_UNAVAILABLE CHAT_REPLY_FAILED "
    "CHAT_REPLY_TIMEOUT ALT_ANSWER_INVALID DISCLAIMER_MISSING SESSION_FAILED UPLOAD_FAILED "
    "REVIEW_FAILED CHAT_FAILED ARCHIVE_FAILED MARKERS_FAILED CHAT_HISTORY_FAILED FAMILY_FAILED "
    "PROFILE_MEMORY_FAILED REGRESSION_FAMILY_UNAVAILABLE UPLOAD_RESPONSE_INVALID "
    "REVIEW_IDENTITY_MISMATCH UNSUPPORTED_SUITE unexpected_error check_failed incomplete_run PATH_BLOCKED "
    "STEP_TIMEOUT TEST_TIMEOUT PLAYWRIGHT_VERSION_UNSUPPORTED PREREQUISITE_BLOCKED "
    "MCP_NAVIGATION_FAILED MCP_SNAPSHOT_FAILED MCP_NOT_CONFIGURED MCP_VERSION_UNVERIFIED "
    "MCP_VERSION_UNSUPPORTED MCP_SDK_VERSION_UNSUPPORTED MCP_SDK_UNAVAILABLE MCP_FAILED "
    "MCP_TOOLS_UNSUPPORTED MCP_TIMEOUT OBSERVATION_TOO_LARGE missing_session_cookie "
    "missing_expected_account_id".split()
)
_ID = re.compile(r"[a-z0-9_-]+\Z")
_TERMINAL_STATUSES = frozenset({"passed", "failed", "timeout", "cancelled", "blocked"})


def _safe_id(value: str | None) -> str | None:
    return value if isinstance(value, str) and _ID.fullmatch(value) else None


class ActionSpan:
    def __init__(self, journal: AgentActionJournal, fields: dict[str, object]):
        self._journal = journal
        self._fields = fields
        self._started = time.monotonic_ns()
        self._finished = False
        self._lock = threading.Lock()

    def finish(self, status: str = "passed", *, error_code: str | None = None) -> None:
        with self._lock:
            if self._finished:
                return
            self._finished = True
            record = self._fields.copy()
            with self._journal._lock:
                self._journal._sequence += 1
                record["sequence"] = self._journal._sequence
                record["timestamp_utc"] = datetime.now(UTC).isoformat()
                self._write_terminal(record, status, error_code)

    def _write_terminal(self, record: dict[str, object], status: str, error_code: str | None) -> None:
        normalized_status = status if status in _TERMINAL_STATUSES else "failed"
        record["status"] = normalized_status
        record["duration_ms"] = max(0, (time.monotonic_ns() - self._started) // 1_000_000)
        if normalized_status != "passed":
            record["error_code"] = (
                error_code
                if isinstance(error_code, str) and error_code in _CODES
                else "UNEXPECTED_ERROR"
            )
        self._journal._write(record)


class AgentActionJournal:
    """Writes one sanitized JSONL record per start and terminal action."""

    def __init__(
        self,
        run_dir: Path,
        target_type: Literal["web", "telegram"],
        *,
        warn: Callable[[str], None] | None = None,
    ) -> None:
        self.path = Path(run_dir) / JOURNAL_FILE
        self._target_type = target_type if target_type in ("web", "telegram") else "web"
        self._run_id = _safe_id(Path(run_dir).name) or ""
        self._warn = warn or (lambda _message: None)
        self._warning_sent = False
        self._available = False
        self._sequence = 0
        self._lock = threading.RLock()
        try:
            with self.path.open("x", encoding="utf-8", newline="\n"):
                pass
            self._available = True
        except OSError:
            self._warn_once()

    @property
    def available(self) -> bool:
        return self._available

    def start(
        self,
        action_type: str,
        *,
        test_id: str | None = None,
        step: int | None = None,
        attempt: int | None = None,
    ) -> ActionSpan:
        with self._lock:
            self._sequence += 1
            fields: dict[str, object] = {
                "schema_version": 1,
                "run_id": self._run_id,
                "target_type": self._target_type,
                "sequence": self._sequence,
                "timestamp_utc": datetime.now(UTC).isoformat(),
                "test_id": _safe_id(test_id),
                "step": (
                    step
                    if isinstance(step, int) and not isinstance(step, bool) and step > 0
                    else None
                ),
                "action_type": (
                    action_type
                    if isinstance(action_type, str) and action_type in _ACTIONS
                    else "action"
                ),
                "status": "started",
            }
            if isinstance(attempt, int) and not isinstance(attempt, bool) and attempt > 0:
                fields["attempt"] = attempt
            self._write(fields)
        return ActionSpan(self, fields)

    @contextmanager
    def action(
        self,
        action_type: str,
        *,
        test_id: str | None = None,
        step: int | None = None,
        attempt: int | None = None,
    ) -> Iterator[ActionSpan]:
        span = self.start(action_type, test_id=test_id, step=step, attempt=attempt)
        try:
            yield span
        except TimeoutError:
            span.finish("timeout", error_code="TIMEOUT")
            raise
        except asyncio.CancelledError:
            span.finish("cancelled", error_code="CANCELLED")
            raise
        except BaseException as error:
            if isinstance(error, AssertionError):
                span.finish("failed", error_code="ASSERTION_FAILED")
            elif isinstance(error, KeyboardInterrupt):
                span.finish("cancelled", error_code="CANCELLED")
            else:
                span.finish("failed", error_code="UNEXPECTED_ERROR")
            raise
        else:
            span.finish()

    def _write(self, record: dict[str, object]) -> None:
        if not self._available:
            return
        try:
            line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            with self._lock:
                with self.path.open("a", encoding="utf-8", newline="\n") as sink:
                    sink.write(line)
                    sink.flush()
        except (OSError, ValueError, TypeError):
            self._available = False
            self._warn_once()

    def _warn_once(self) -> None:
        if not self._warning_sent:
            self._warning_sent = True
            try:
                self._warn("Action journal unavailable; execution continues without action records.")
            except Exception:
                pass
