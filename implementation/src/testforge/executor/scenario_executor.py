"""Scenario executor - runs scenarios against bots."""

import asyncio
import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import ContextManager

from testforge.account_lock import AccountRunBlocked, hold_test_account
from testforge.executor.validators import ValidationError, validate_expect
from testforge.reporting.agent_actions import ActionSpan, AgentActionJournal
from testforge.scenarios.models import (
    ActionType,
    ExecutionTrace,
    ExpectCondition,
    Scenario,
    ScenarioResult,
    Step,
    StepTrace,
)
from testforge.telegram.models import TelegramUpdate
from testforge.telegram.protocol import TelegramBot
from testforge.telegram.user_bot import TelegramUserBot


class ExecutionError(Exception):
    """Raised when scenario execution fails."""

    pass


@dataclass
class _Progress:
    """Mutable run state, shared so a timeout can still report what ran."""

    executed: int = 0
    passed: int = 0
    failed: int = 0
    error: str | None = None
    first_failed_index: int | None = None
    steps: list[StepTrace] = field(default_factory=list)
    captures: dict[str, str] = field(default_factory=dict)
    current: StepTrace | None = None
    journal: AgentActionJournal | None = None
    test_id: str | None = None

    def record_failure(self, index: int, message: str) -> None:
        """Remember the first failure only."""
        if self.first_failed_index is None:
            self.first_failed_index = index
            self.error = message


def _reply_texts(updates: list[TelegramUpdate]) -> list[str]:
    return [update.message.text for update in updates if update.message and update.message.text]


class ScenarioExecutor:
    """
    Executes test scenarios against Telegram bots.

    Supports both MockTelegramBot (for fast tests) and RealTelegramBot
    (for E2E validation).
    """

    def __init__(self, bot: TelegramBot, verbose: bool = False):
        """
        Initialize executor.

        Args:
            bot: Bot instance (MockTelegramBot or RealTelegramBot)
            verbose: Enable verbose logging
        """
        self.bot = bot
        self.verbose = verbose
        self.logs: list[str] = []
        self.screenshots: list[str] = []
        self._run_started = 0.0

    def _log(self, message: str) -> None:
        """Log a message."""
        self.logs.append(message)
        if self.verbose:
            print(f"[Executor] {message}")

    def _elapsed(self) -> float:
        """Seconds since the current run started."""
        return time.perf_counter() - self._run_started

    async def run(
        self, scenario: Scenario, *, journal: AgentActionJournal | None = None
    ) -> ScenarioResult:
        """
        Run a scenario.

        The bot is reset first so state from a previous scenario cannot leak in.
        Each expectation consumes every update received since the previous check.

        A scenario passes only if every step passed; a failed non-critical step
        lets the remaining steps run but still fails the scenario.

        The result carries an ExecutionTrace with one entry per step that started.

        Args:
            scenario: Scenario to execute

        Returns:
            ScenarioResult with execution details
        """
        run_span = journal.start("run", test_id=scenario.id) if journal else None
        try:
            if isinstance(self.bot, TelegramUserBot):
                account_id = self.bot.test_account_id
                if not account_id:
                    raise AccountRunBlocked("TEST_ACCOUNT_ID_REQUIRED")
                expected_user_id = self.bot.expected_user_id
                actual_user_id = self.bot.authenticated_user_id
                if (
                    not isinstance(expected_user_id, int)
                    or isinstance(expected_user_id, bool)
                    or expected_user_id <= 0
                    or actual_user_id is None
                ):
                    raise AccountRunBlocked("TELEGRAM_ACCOUNT_UNVERIFIED")
                if actual_user_id != expected_user_id:
                    raise AccountRunBlocked("TELEGRAM_ACCOUNT_MISMATCH")
                with hold_test_account(account_id):
                    return await self._run_with_journal(scenario, journal, run_span)
            return await self._run_with_journal(scenario, journal, run_span)
        except AccountRunBlocked as exc:
            if run_span is not None:
                run_span.finish("blocked", error_code=exc.code)
            raise

    async def _run_with_journal(
        self,
        scenario: Scenario,
        journal: AgentActionJournal | None,
        run_span: ActionSpan | None,
    ) -> ScenarioResult:
        try:
            self.bot.reset()
        except (asyncio.CancelledError, KeyboardInterrupt):
            if run_span is not None:
                run_span.finish("cancelled", error_code="CANCELLED")
            raise
        except BaseException:
            if run_span is not None:
                run_span.finish("failed", error_code="UNEXPECTED_ERROR")
            raise
        self.logs = []
        self.screenshots = []

        self._log(f"Starting scenario: {scenario.id}")
        started_at = datetime.now(timezone.utc)
        self._run_started = time.perf_counter()
        progress = _Progress(journal=journal, test_id=scenario.id)
        try:
            await asyncio.wait_for(
                self._run_steps(scenario, progress),
                timeout=scenario.timeout_sec,
            )
        except asyncio.TimeoutError:
            # The step that was in flight never finished: count it as failed
            message = f"Scenario timed out after {scenario.timeout_sec}s"
            progress.failed += 1
            if progress.first_failed_index is None:
                progress.first_failed_index = progress.executed
            progress.error = message
            if progress.current is not None:
                self._finish_step(progress, scenario.steps[progress.current.index], message)
            self._log(f"✗ {message}")
            if run_span is not None:
                run_span.finish("timeout", error_code="SCENARIO_TIMEOUT")
        except (asyncio.CancelledError, KeyboardInterrupt):
            if run_span is not None:
                run_span.finish("cancelled", error_code="CANCELLED")
            raise
        except BaseException:
            if run_span is not None:
                run_span.finish("failed", error_code="UNEXPECTED_ERROR")
            raise

        passed = progress.failed == 0
        if run_span is not None:
            run_span.finish("passed" if passed else "failed", error_code="STEP_FAILED")
        duration = self._elapsed()
        self._log(
            f"Scenario finished: {'PASSED' if passed else 'FAILED'} "
            f"({progress.passed}/{progress.executed} steps passed, {duration:.2f}s)"
        )

        trace = ExecutionTrace(
            scenario_id=scenario.id,
            started_at=started_at,
            duration_sec=duration,
            passed=passed,
            error=progress.error,
            steps=progress.steps,
            captures=progress.captures,
        )

        return ScenarioResult(
            scenario_id=scenario.id,
            passed=passed,
            duration_sec=duration,
            steps_executed=progress.executed,
            steps_passed=progress.passed,
            steps_failed=progress.failed,
            error=progress.error,
            failed_step_index=progress.first_failed_index,
            logs=list(self.logs),
            screenshots=list(self.screenshots),
            trace=trace,
        )

    async def _run_steps(self, scenario: Scenario, progress: _Progress) -> None:
        """Execute steps in order, stopping at the first critical failure."""
        for idx, step in enumerate(scenario.steps):
            self._log(f"Step {idx + 1}/{len(scenario.steps)}: {step.action.value}")

            record = StepTrace(index=idx, action=step.action, started_sec=self._elapsed(), passed=False)
            progress.steps.append(record)
            progress.current = record

            error: str | None = None
            step_span = (
                progress.journal.start(
                    "scenario_step", test_id=scenario.id, step=idx + 1, attempt=1
                )
                if progress.journal
                else None
            )
            try:
                await self._execute_step(step, record, progress)
            except Exception as e:
                # Any step error (including bot/network errors) is a step failure,
                # not a crash that loses the rest of the result.
                error = (
                    str(e)
                    if isinstance(e, (ValidationError, ExecutionError))
                    else f"{type(e).__name__}: {e}"
                )
            except (asyncio.CancelledError, KeyboardInterrupt):
                if step_span is not None:
                    step_span.finish("cancelled", error_code="CANCELLED")
                raise
            except BaseException:
                if step_span is not None:
                    step_span.finish("failed", error_code="UNEXPECTED_ERROR")
                raise

            self._finish_step(progress, step, error)
            if step_span is not None:
                step_span.finish(
                    "passed" if error is None else "failed",
                    error_code=None if error is None else "STEP_FAILED",
                )
            progress.executed += 1

            if error is None:
                progress.passed += 1
                self._log(f"  ✓ Step {idx + 1} passed")
                continue

            progress.failed += 1
            progress.record_failure(idx, error)
            if step.critical:
                self._log(f"  ✗ Step {idx + 1} FAILED (critical): {error}")
                return
            self._log(f"  ⚠ Step {idx + 1} FAILED (non-critical): {error}")

    def _finish_step(self, progress: _Progress, step: Step, error: str | None) -> None:
        """Close the step in flight: record its outcome, duration and captured replies."""
        record = progress.current
        record.duration_sec = self._elapsed() - record.started_sec
        record.passed = error is None
        record.error = error
        if step.capture:
            progress.captures[step.capture] = "\n".join(record.replies)
        progress.current = None

    async def _execute_step(
        self, step: Step, record: StepTrace, progress: _Progress
    ) -> None:
        """
        Execute a single step.

        Args:
            step: Step to execute
            record: Trace entry for this step, filled in while it runs

        Raises:
            ExecutionError: If step execution fails
            ValidationError: If expect condition not met
        """
        if step.action == ActionType.SEND_MESSAGE:
            await self._handle_send_message(step, record, progress)

        elif step.action == ActionType.SEND_DOCUMENT:
            await self._handle_send_document(step, record, progress)

        elif step.action == ActionType.WAIT:
            await self._handle_wait(step, progress)

        elif step.action == ActionType.EXPECT_RESPONSE:
            await self._handle_expect_response(step, record, progress)

        elif step.action == ActionType.VERIFY_STATE:
            await self._handle_verify_state(step, progress)

        else:
            raise ExecutionError(f"Unknown action type: {step.action}")

    async def _handle_send_message(
        self, step: Step, record: StepTrace, progress: _Progress
    ) -> None:
        """
        Handle send_message action.

        Sends a text message to the bot and optionally validates response.
        """
        if not step.text:
            raise ExecutionError("send_message requires 'text' field")

        self._log(f"  → Sending message: {step.text}")
        record.sent = step.text

        with self._journal_action(progress, "send_message", record):
            await self.bot.send_message(step.text)

        if step.expect:
            await self._check_replies(step.expect, record, progress)

    async def _handle_send_document(
        self, step: Step, record: StepTrace, progress: _Progress
    ) -> None:
        """
        Handle send_document action.

        Uploads a document to the bot and optionally validates response.
        """
        if not step.document_path:
            raise ExecutionError("send_document requires 'document_path' field")

        doc_path = Path(step.document_path)
        self._log(f"  → Sending document: {doc_path.name}")
        record.sent = doc_path.name

        with self._journal_action(progress, "send_document", record):
            await self.bot.send_document(doc_path, caption=step.caption)

        if step.expect:
            await self._check_replies(step.expect, record, progress)

    async def _handle_wait(self, step: Step, progress: _Progress) -> None:
        """
        Handle wait action.

        Waits for a specified duration.
        """
        if not step.duration_sec or step.duration_sec <= 0:
            raise ExecutionError("wait requires 'duration_sec' > 0")

        self._log(f"  ⏳ Waiting {step.duration_sec}s...")
        with self._journal_action(progress, "wait", progress.current):
            await asyncio.sleep(step.duration_sec)

    async def _handle_expect_response(
        self, step: Step, record: StepTrace, progress: _Progress
    ) -> None:
        """
        Handle expect_response action.

        Waits for bot responses and validates them.
        """
        if not step.expect:
            raise ExecutionError("expect_response requires 'expect' field")

        await self._check_replies(step.expect, record, progress)

    async def _check_replies(
        self, expect: ExpectCondition, record: StepTrace, progress: _Progress
    ) -> None:
        """Wait for the bot, keep every reply on the trace, then validate them."""
        with self._journal_action(progress, "wait_response", record):
            if expect.delay_sec:
                await asyncio.sleep(expect.delay_sec)
            updates = await self.bot.get_updates()
        record.replies.extend(_reply_texts(updates))

        self._log(f"  ← Received {len(updates)} response(s)")
        with self._journal_action(progress, "validate_response", record) as span:
            try:
                validate_expect(expect, updates)
            except ValidationError:
                if span is not None:
                    span.finish("failed", error_code="VALIDATION_FAILED")
                raise

    async def _handle_verify_state(self, step: Step, progress: _Progress) -> None:
        """
        Handle verify_state action.

        Verifies bot internal state (for testing purposes).
        """
        # Failing loudly: a stub that reported success would turn any scenario
        # using verify_state into a false pass.
        with self._journal_action(progress, "verify_state", progress.current):
            raise ExecutionError("verify_state is not implemented yet")

    @staticmethod
    def _journal_action(
        progress: _Progress,
        action_type: str,
        record: StepTrace | None,
    ) -> ContextManager[ActionSpan | None]:
        journal = progress.journal
        if journal is None:
            return nullcontext(None)
        step = record.index + 1 if record is not None else None
        return journal.action(
            action_type,
            test_id=progress.test_id,
            step=step,
            attempt=1,
        )
