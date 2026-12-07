import asyncio
import json
from pathlib import Path

import pytest

from testforge.reporting.agent_actions import AgentActionJournal


def events(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_journal_writes_ordered_start_and_terminal_events_with_safe_fields(tmp_path: Path) -> None:
    run = tmp_path / "run-1"
    run.mkdir()
    journal = AgentActionJournal(run, "web")
    span = journal.start("click", test_id="case-1", step=2, attempt=1)
    span.finish()
    span.finish("failed", error_code="TIMEOUT")

    records = events(run / "agent-actions.jsonl")
    assert [record["sequence"] for record in records] == [1, 2]
    assert records[0] == {
        "schema_version": 1,
        "run_id": "run-1",
        "target_type": "web",
        "sequence": 1,
        "timestamp_utc": records[0]["timestamp_utc"],
        "test_id": "case-1",
        "step": 2,
        "action_type": "click",
        "status": "started",
        "attempt": 1,
    }
    assert records[1]["status"] == "passed"
    assert records[1]["duration_ms"] >= 0
    assert "error_code" not in records[1]


def test_context_manager_redacts_exceptions_and_classifies_errors(tmp_path: Path) -> None:
    run = tmp_path / "run-2"
    run.mkdir()
    journal = AgentActionJournal(run, "telegram")
    secret = "cookie=do-not-log"
    with pytest.raises(AssertionError, match=secret):
        with journal.action("assert_text", test_id="case-2"):
            raise AssertionError(secret)

    records = events(run / "agent-actions.jsonl")
    assert records[-1]["status"] == "failed"
    assert records[-1]["error_code"] == "ASSERTION_FAILED"
    assert secret not in (run / "agent-actions.jsonl").read_text(encoding="utf-8")
    assert set(records[-1]) <= {
        "schema_version", "run_id", "target_type", "sequence", "timestamp_utc",
        "test_id", "step", "action_type", "status", "duration_ms", "error_code",
    }


def test_timeout_and_cancellation_have_fixed_codes(tmp_path: Path) -> None:
    run = tmp_path / "run-3"
    run.mkdir()
    journal = AgentActionJournal(run, "web")
    with pytest.raises(TimeoutError):
        with journal.action("wait"):
            raise TimeoutError("sensitive detail")
    with pytest.raises(KeyboardInterrupt):
        with journal.action("wait_response"):
            raise KeyboardInterrupt("private")
    with pytest.raises(asyncio.CancelledError):
        with journal.action("wait_response"):
            raise asyncio.CancelledError("private")

    terminals = events(run / "agent-actions.jsonl")[1::2]
    assert [(row["status"], row["error_code"]) for row in terminals] == [
        ("timeout", "TIMEOUT"), ("cancelled", "CANCELLED"), ("cancelled", "CANCELLED")
    ]


def test_untrusted_ids_and_action_types_are_replaced(tmp_path: Path) -> None:
    run = tmp_path / "run-4"
    run.mkdir()
    journal = AgentActionJournal(run, "web")
    journal.start("free text with secret", test_id="cookie=secret", step=0).finish(
        "failed", error_code="raw error"
    )

    row = events(run / "agent-actions.jsonl")[1]
    assert row["action_type"] == "action"
    assert row["test_id"] is None
    assert row["step"] is None
    assert row["error_code"] == "UNEXPECTED_ERROR"


def test_existing_sink_is_never_overwritten(tmp_path: Path) -> None:
    run = tmp_path / "run-5"
    run.mkdir()
    path = run / "agent-actions.jsonl"
    path.write_text("existing\n", encoding="utf-8")
    warnings: list[str] = []
    journal = AgentActionJournal(run, "web", warn=warnings.append)

    assert journal.available is False
    assert path.read_text(encoding="utf-8") == "existing\n"
    assert len(warnings) == 1
    journal.start("click").finish()
    assert len(warnings) == 1


def test_sink_write_failure_disables_journal_without_raising(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = tmp_path / "run-6"
    run.mkdir()
    warnings: list[str] = []
    journal = AgentActionJournal(run, "web", warn=warnings.append)

    original_open = Path.open

    def fail_append(path: Path, *args: object, **kwargs: object):
        if path == journal.path and args and args[0] == "a":
            raise OSError("private path details")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_append)
    span = journal.start("click")
    span.finish("failed", error_code="TIMEOUT")

    assert journal.available is False
    assert len(warnings) == 1
    assert "private path details" not in warnings[0]


def test_blocked_terminal_preserves_allowlisted_error_code(tmp_path: Path) -> None:
    run = tmp_path / "run-7"
    run.mkdir()
    journal = AgentActionJournal(run, "web")
    journal.start("run").finish("blocked", error_code="PREREQUISITE_BLOCKED")

    terminal = events(run / "agent-actions.jsonl")[1]
    assert terminal["status"] == "blocked"
    assert terminal["error_code"] == "PREREQUISITE_BLOCKED"


@pytest.mark.parametrize("code", [
    "ARCHIVE_FAILED", "MARKERS_FAILED", "CHAT_HISTORY_FAILED", "FAMILY_FAILED",
    "PROFILE_MEMORY_FAILED", "REGRESSION_FAMILY_UNAVAILABLE", "UPLOAD_RESPONSE_INVALID",
    "REVIEW_IDENTITY_MISMATCH",
])
def test_beta_suite_codes_are_preserved(tmp_path: Path, code: str) -> None:
    run = tmp_path / "run-suite"
    run.mkdir()
    journal = AgentActionJournal(run, "web")
    journal.start("verify_state").finish("failed", error_code=code)

    terminal = events(run / "agent-actions.jsonl")[1]
    assert terminal["error_code"] == code
