"""Integration tests for ScenarioExecutor."""

import json
import asyncio
from pathlib import Path

import pytest

from testforge.executor import ScenarioExecutor
from testforge.scenarios import load_scenario
from testforge.telegram import MockTelegramBot
from testforge.reporting import RunStore


class TestScenarioExecutor:
    """Test ScenarioExecutor with MockTelegramBot."""

    @pytest.fixture
    def bot(self):
        """Create MockTelegramBot instance."""
        return MockTelegramBot(responses_dir="fixtures/mock_responses")

    @pytest.fixture
    def executor(self, bot):
        """Create ScenarioExecutor instance."""
        return ScenarioExecutor(bot=bot, verbose=False)

    @pytest.fixture
    def scenarios_dir(self):
        """Path to fixture scenarios."""
        return Path("tests/fixtures/scenarios")

    @pytest.mark.asyncio
    async def test_smoke_test_scenario(self, executor, scenarios_dir):
        """Run smoke_test scenario."""
        scenario = load_scenario(scenarios_dir / "smoke_test.yaml")
        result = await executor.run(scenario)

        assert result.scenario_id == "smoke_test"
        assert result.passed is True
        assert result.steps_executed == 3
        assert result.steps_passed == 3
        assert result.steps_failed == 0
        assert result.error is None
        assert result.duration_sec > 0

    @pytest.mark.asyncio
    async def test_profile_setup_scenario(self, executor, scenarios_dir):
        """Run profile_setup scenario."""
        scenario = load_scenario(scenarios_dir / "profile_setup.yaml")
        result = await executor.run(scenario)

        assert result.scenario_id == "profile_setup"
        assert result.passed is True
        assert result.steps_executed == 6
        assert result.steps_passed == 6
        assert result.steps_failed == 0

    @pytest.mark.asyncio
    async def test_multi_step_scenario(self, executor, scenarios_dir):
        """Run multi_step scenario (full E2E flow)."""
        scenario = load_scenario(scenarios_dir / "multi_step.yaml")

        result = await executor.run(scenario)

        assert result.scenario_id == "multi_step"
        assert result.error is None
        assert result.passed is True
        assert result.steps_executed == 11
        assert result.steps_failed == 0
        assert result.duration_sec > 0

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "name",
        ["smoke_test", "profile_setup", "document_upload", "multi_step", "env_var_test"],
    )
    async def test_every_fixture_scenario_passes(self, executor, scenarios_dir, name):
        """Every shipped fixture scenario must pass against the mock bot."""
        result = await executor.run(load_scenario(scenarios_dir / f"{name}.yaml"))

        assert result.error is None
        assert result.steps_failed == 0
        assert result.passed is True

    @pytest.mark.asyncio
    async def test_expectation_consumes_pending_updates(self, executor, tmp_path):
        """Each expectation consumes everything received since the previous check."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        doc = tmp_path / "doc.pdf"
        doc.write_text("x")
        scenario = Scenario(
            id="test_consume",
            description="Upload acknowledged; /analyze then consumes acknowledgement and interpretation",
            steps=[
                Step(action=ActionType.SEND_DOCUMENT, document_path=str(doc)),
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/analyze",
                    expect=ExpectCondition(response_count=2),
                ),
                Step(
                    action=ActionType.EXPECT_RESPONSE,
                    expect=ExpectCondition(response_count=0),
                ),
            ],
        )

        result = await executor.run(scenario)
        assert result.passed is True

    @pytest.mark.asyncio
    async def test_executor_logs_steps(self, executor, scenarios_dir):
        """Executor should log each step."""
        scenario = load_scenario(scenarios_dir / "smoke_test.yaml")
        result = await executor.run(scenario)

        # Should have logs for each step
        assert len(result.logs) > 0
        assert any("Starting scenario" in log for log in result.logs)
        assert any("Step 1" in log for log in result.logs)

    @pytest.mark.asyncio
    async def test_executor_resets_bot_between_runs(self, bot, scenarios_dir):
        """Bot should be reset between scenario runs."""
        executor = ScenarioExecutor(bot=bot)

        # Run scenario 1
        scenario1 = load_scenario(scenarios_dir / "smoke_test.yaml")
        await executor.run(scenario1)

        # Reset bot manually (in real use, this would happen automatically)
        bot.reset()

        # Run scenario 2
        scenario2 = load_scenario(scenarios_dir / "profile_setup.yaml")
        result2 = await executor.run(scenario2)

        # Should work fine
        assert result2.passed is True

    @pytest.mark.asyncio
    async def test_expect_contains_validation(self, executor):
        """Expect 'contains' should validate response text."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="test_contains",
            description="Test contains validation",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(contains="Этот бот"),
                )
            ],
        )

        result = await executor.run(scenario)
        assert result.passed is True

    @pytest.mark.asyncio
    async def test_expect_contains_failure(self, executor):
        """Expect 'contains' should fail if text not found."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="test_contains_fail",
            description="Test contains failure",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(contains="NONEXISTENT_TEXT_XYZ"),
                )
            ],
        )

        result = await executor.run(scenario)
        assert result.passed is False
        assert result.steps_failed == 1
        assert "Expected response to contain" in result.error

    @pytest.mark.asyncio
    async def test_run_store_journals_telegram_actions_without_logging_payloads(self, tmp_path):
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="journal_test",
            description="Journal Telegram mock activity",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(contains="not-in-the-reply"),
                )
            ],
        )
        store = RunStore(tmp_path / "runs")
        result, run_dir = await store.run_scenario(
            ScenarioExecutor(bot=MockTelegramBot()), scenario
        )

        rows = [
            json.loads(line)
            for line in (run_dir / "agent-actions.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        starts = [row for row in rows if row["status"] == "started"]
        terminals = [row for row in rows if row["status"] not in ("started", "running")]
        assert result.passed is False
        assert result.trace is not None
        assert (run_dir / "trace.json").is_file()
        assert (run_dir / "cost.json").is_file()
        assert [row["sequence"] for row in rows] == list(range(1, len(rows) + 1))
        assert starts[0]["action_type"] == "run"
        assert starts[0]["target_type"] == "telegram"
        assert any(row["action_type"] == "send_message" and row["status"] == "passed" for row in terminals)
        assert any(
            row["action_type"] == "validate_response"
            and row["status"] == "failed"
            and row["error_code"] == "VALIDATION_FAILED"
            for row in terminals
        )
        journal_text = (run_dir / "agent-actions.jsonl").read_text(encoding="utf-8")
        assert "/start" not in journal_text
        assert "not-in-the-reply" not in journal_text

    @pytest.mark.asyncio
    async def test_successful_run_journals_one_based_step_and_legacy_artifacts(self, tmp_path, capsys):
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="journal_success",
            description="Journal a successful synthetic Telegram exchange",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(contains="Этот бот"),
                )
            ],
        )
        store = RunStore(tmp_path / "runs")
        result, run_dir = await store.run_scenario(
            ScenarioExecutor(bot=MockTelegramBot()), scenario
        )
        rows = [
            json.loads(line)
            for line in (run_dir / "agent-actions.jsonl").read_text(encoding="utf-8").splitlines()
        ]

        assert result.passed is True
        assert json.loads((run_dir / "trace.json").read_text(encoding="utf-8"))["passed"] is True
        assert json.loads((run_dir / "cost.json").read_text(encoding="utf-8"))["scenario_id"] == scenario.id
        assert [row["sequence"] for row in rows] == list(range(1, len(rows) + 1))
        assert rows[0]["action_type"] == "run"
        assert rows[0]["run_id"] == run_dir.name
        assert next(row for row in rows if row["action_type"] == "send_message")["step"] == 1
        action_types = [row["action_type"] for row in rows]
        assert action_types.index("send_message") < action_types.index("wait_response")
        assert action_types.index("wait_response") < action_types.index("validate_response")
        output = capsys.readouterr().out
        assert "Trace:" in output
        assert "Actions:" in output

    @pytest.mark.asyncio
    async def test_scenario_timeout_closes_run_and_inflight_actions(self, tmp_path):
        from testforge.scenarios import ActionType, Scenario, Step

        class HangingBot(MockTelegramBot):
            async def send_message(self, text):
                await asyncio.Event().wait()

        scenario = Scenario(
            id="journal_timeout",
            description="Timeout a synthetic send",
            timeout_sec=1,
            steps=[Step(action=ActionType.SEND_MESSAGE, text="safe-test-payload")],
        )
        result, run_dir = await RunStore(tmp_path / "runs").run_scenario(
            ScenarioExecutor(bot=HangingBot()), scenario
        )
        rows = [
            json.loads(line)
            for line in (run_dir / "agent-actions.jsonl").read_text(encoding="utf-8").splitlines()
        ]

        assert result.passed is False
        assert rows[-1]["action_type"] == "run"
        assert rows[-1]["status"] == "timeout"
        assert rows[-1]["error_code"] == "SCENARIO_TIMEOUT"
        assert any(row["action_type"] == "send_message" and row["status"] == "cancelled" for row in rows)
        assert any(row["action_type"] == "scenario_step" and row["status"] == "cancelled" for row in rows)

    @pytest.mark.asyncio
    async def test_external_cancellation_closes_run_and_inflight_actions(self, tmp_path):
        from testforge.reporting.agent_actions import AgentActionJournal
        from testforge.scenarios import ActionType, Scenario, Step

        scenario = Scenario(
            id="journal_cancel",
            description="Cancel a synthetic wait",
            steps=[Step(action=ActionType.WAIT, duration_sec=10)],
        )
        run_dir = tmp_path / "cancel-run"
        run_dir.mkdir()
        journal = AgentActionJournal(run_dir, "telegram")
        task = asyncio.create_task(
            ScenarioExecutor(bot=MockTelegramBot()).run(scenario, journal=journal)
        )
        while not any(
            json.loads(line)["action_type"] == "wait"
            and json.loads(line)["status"] == "started"
            for line in journal.path.read_text(encoding="utf-8").splitlines()
        ):
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        rows = [json.loads(line) for line in journal.path.read_text(encoding="utf-8").splitlines()]
        assert rows[-1]["action_type"] == "run"
        assert rows[-1]["status"] == "cancelled"
        assert rows[-1]["error_code"] == "CANCELLED"
        assert any(row["action_type"] == "scenario_step" and row["status"] == "cancelled" for row in rows)

    @pytest.mark.asyncio
    async def test_reset_failure_still_records_run_and_prints_journal_path(self, tmp_path, capsys):
        from testforge.scenarios import ActionType, Scenario, Step

        secret = "private-reset-detail"

        class BrokenResetBot(MockTelegramBot):
            def reset(self):
                raise RuntimeError(secret)

        scenario = Scenario(
            id="journal_reset_failure",
            description="Fail during mock setup",
            steps=[Step(action=ActionType.WAIT, duration_sec=0.01)],
        )
        store = RunStore(tmp_path / "runs")
        with pytest.raises(RuntimeError, match=secret):
            await store.run_scenario(ScenarioExecutor(bot=BrokenResetBot()), scenario)

        run_dir = next((tmp_path / "runs").glob("run-*"))
        rows = [
            json.loads(line)
            for line in (run_dir / "agent-actions.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        assert [row["status"] for row in rows] == ["started", "failed"]
        assert all(row["action_type"] == "run" for row in rows)
        assert secret not in (run_dir / "agent-actions.jsonl").read_text(encoding="utf-8")
        assert "Actions:" in capsys.readouterr().out

    @pytest.mark.asyncio
    async def test_unavailable_journal_does_not_block_trace_and_cost_save(
        self, tmp_path, capsys, monkeypatch
    ):
        from testforge.scenarios import ActionType, Scenario, Step

        original_open = Path.open

        def fail_journal_creation(path, mode="r", *args, **kwargs):
            if path.name == "agent-actions.jsonl" and mode == "x":
                raise OSError("private filesystem detail")
            return original_open(path, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", fail_journal_creation)
        scenario = Scenario(
            id="journal_unavailable",
            description="Run with journal storage disabled",
            steps=[Step(action=ActionType.WAIT, duration_sec=0.01)],
        )
        result, run_dir = await RunStore(tmp_path / "runs").run_scenario(
            ScenarioExecutor(bot=MockTelegramBot()), scenario
        )

        output = capsys.readouterr().out
        assert result.passed is True
        assert (run_dir / "trace.json").is_file()
        assert (run_dir / "cost.json").is_file()
        assert not (run_dir / "agent-actions.jsonl").exists()
        assert "Trace:" in output
        assert "Actions:" not in output
        assert "private filesystem detail" not in output

    @pytest.mark.asyncio
    async def test_parallel_runs_keep_journal_sequences_and_run_ids_isolated(self, tmp_path):
        from testforge.scenarios import ActionType, Scenario, Step

        scenario = Scenario(
            id="parallel_journal",
            description="Two independent mock runs",
            steps=[Step(action=ActionType.WAIT, duration_sec=0.01)],
        )
        store = RunStore(tmp_path / "runs")
        runs = await asyncio.gather(
            store.run_scenario(ScenarioExecutor(bot=MockTelegramBot()), scenario),
            store.run_scenario(ScenarioExecutor(bot=MockTelegramBot()), scenario),
        )

        assert runs[0][1] != runs[1][1]
        for _result, run_dir in runs:
            rows = [
                json.loads(line)
                for line in (run_dir / "agent-actions.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            assert rows[0]["run_id"] == run_dir.name
            assert [row["sequence"] for row in rows] == list(range(1, len(rows) + 1))

    @pytest.mark.asyncio
    async def test_existing_run_api_has_no_journal_side_effect(self, tmp_path):
        from testforge.scenarios import ActionType, Scenario, Step

        scenario = Scenario(
            id="legacy_journal_test",
            description="Keep legacy executor callers artifact-compatible",
            steps=[Step(action=ActionType.WAIT, duration_sec=0.01)],
        )
        result = await ScenarioExecutor(bot=MockTelegramBot()).run(scenario)
        run_dir = RunStore(tmp_path / "runs").save_run(result)

        assert (run_dir / "trace.json").is_file()
        assert (run_dir / "cost.json").is_file()
        assert not (run_dir / "agent-actions.jsonl").exists()

    @pytest.mark.asyncio
    async def test_expect_response_count(self, executor):
        """Expect response_count should validate number of responses."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="test_response_count",
            description="Test response count",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(response_count=1),
                )
            ],
        )

        result = await executor.run(scenario)
        assert result.passed is True

    @pytest.mark.asyncio
    async def test_wait_action(self, executor):
        """Wait action should pause execution."""
        from testforge.scenarios import ActionType, Scenario, Step
        import time

        scenario = Scenario(
            id="test_wait",
            description="Test wait action",
            steps=[
                Step(action=ActionType.WAIT, duration_sec=0.5),
            ],
        )

        start = time.perf_counter()
        result = await executor.run(scenario)
        duration = time.perf_counter() - start

        assert result.passed is True
        assert duration >= 0.4  # At least 0.4s (with some tolerance)

    @pytest.mark.asyncio
    async def test_non_critical_step_continues(self, executor):
        """Non-critical step failure should not stop scenario."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="test_non_critical",
            description="Test non-critical step",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(contains="WILL_FAIL"),
                    critical=False,  # Non-critical
                ),
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/help",
                    expect=ExpectCondition(contains="Справка"),
                    critical=True,  # This should still run
                ),
            ],
        )

        result = await executor.run(scenario)

        # Scenario should continue despite first step failing
        assert result.steps_executed == 2
        assert result.steps_passed == 1
        assert result.steps_failed == 1
        # A non-critical failure lets later steps run but still fails the scenario,
        # and the first failure is reported even though it did not stop the run.
        assert result.passed is False
        assert result.failed_step_index == 0
        assert "WILL_FAIL" in result.error

    @pytest.mark.asyncio
    async def test_critical_step_stops_scenario(self, executor):
        """Critical step failure should stop scenario."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="test_critical",
            description="Test critical step",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(contains="WILL_FAIL"),
                    critical=True,  # Critical!
                ),
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/help",  # This should NOT run
                ),
            ],
        )

        result = await executor.run(scenario)

        # Scenario should stop after first critical failure
        assert result.passed is False
        assert result.steps_executed == 1
        assert result.steps_failed == 1
        assert result.failed_step_index == 0

    @pytest.mark.asyncio
    async def test_send_document_action(self, executor, tmp_path):
        """Send document action should upload file."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        # Create test document
        test_doc = tmp_path / "test.pdf"
        test_doc.write_text("Fake PDF")

        scenario = Scenario(
            id="test_send_doc",
            description="Test send document",
            steps=[
                Step(
                    action=ActionType.SEND_DOCUMENT,
                    document_path=str(test_doc),
                    caption="Test document",
                    expect=ExpectCondition(contains="получен"),
                ),
            ],
        )

        result = await executor.run(scenario)
        assert result.passed is True

    @pytest.mark.asyncio
    async def test_expect_response_action(self, executor):
        """Expect response action should validate pending responses."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="test_expect_response",
            description="Test expect_response action",
            steps=[
                # Send message (generates response)
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                ),
                # Check response separately
                Step(
                    action=ActionType.EXPECT_RESPONSE,
                    expect=ExpectCondition(contains="бот"),
                ),
            ],
        )

        result = await executor.run(scenario)
        assert result.passed is True
        assert result.steps_executed == 2

    @pytest.mark.asyncio
    async def test_regex_validation(self, executor):
        """Expect matches_regex should validate with regex."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="test_regex",
            description="Test regex validation",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(matches_regex=r"бот.*анализ"),
                ),
            ],
        )

        result = await executor.run(scenario)
        assert result.passed is True

    @pytest.mark.asyncio
    async def test_not_contains_validation(self, executor):
        """Expect not_contains should fail if text is found."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        scenario = Scenario(
            id="test_not_contains",
            description="Test not_contains validation",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(not_contains="NONEXISTENT"),
                ),
            ],
        )

        result = await executor.run(scenario)
        assert result.passed is True

        # Test failure case
        scenario_fail = Scenario(
            id="test_not_contains_fail",
            description="Test not_contains failure",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(not_contains="бот"),  # This IS in response
                ),
            ],
        )

        result_fail = await executor.run(scenario_fail)
        assert result_fail.passed is False

    @pytest.mark.asyncio
    async def test_scenario_timeout_is_enforced(self, executor):
        """A scenario that outlasts timeout_sec fails with a timeout error."""
        import time

        from testforge.scenarios import ActionType, Scenario, Step

        scenario = Scenario(
            id="test_timeout",
            description="Wait longer than the scenario timeout",
            timeout_sec=1,
            steps=[
                Step(action=ActionType.WAIT, duration_sec=0.1),
                Step(action=ActionType.WAIT, duration_sec=30),
            ],
        )

        start = time.perf_counter()
        result = await executor.run(scenario)
        elapsed = time.perf_counter() - start

        assert elapsed < 5  # would be ~30s if the timeout were ignored
        assert result.passed is False
        assert "timed out" in result.error
        assert result.steps_executed == 1  # the first wait completed
        assert result.steps_failed == 1  # the in-flight wait counts as failed
        assert result.failed_step_index == 1

    @pytest.mark.asyncio
    async def test_unexpected_bot_error_becomes_step_failure(self):
        """A bot/network error fails the step instead of escaping run()."""
        from testforge.scenarios import ActionType, Scenario, Step

        class ExplodingBot:
            sent_messages: list = []

            def reset(self):
                pass

            async def send_message(self, text):
                raise RuntimeError("boom")

            async def get_updates(self, timeout=10):
                return []

        scenario = Scenario(
            id="test_exploding_bot",
            description="Bot raises on send",
            steps=[
                Step(action=ActionType.SEND_MESSAGE, text="/start"),
                Step(action=ActionType.WAIT, duration_sec=0.1),
            ],
        )

        result = await ScenarioExecutor(bot=ExplodingBot()).run(scenario)

        assert result.passed is False
        assert result.steps_failed == 1
        assert result.steps_executed == 1  # critical failure stopped the run
        assert result.failed_step_index == 0
        assert "RuntimeError: boom" in result.error

    @pytest.mark.asyncio
    async def test_verify_state_is_not_a_false_pass(self, executor):
        """The unimplemented verify_state action must fail, not silently pass."""
        from testforge.scenarios import ActionType, Scenario, Step

        scenario = Scenario(
            id="test_verify_state",
            description="verify_state placeholder",
            steps=[Step(action=ActionType.VERIFY_STATE)],
        )

        result = await executor.run(scenario)

        assert result.passed is False
        assert "not implemented" in result.error

    @pytest.mark.asyncio
    async def test_executor_resets_bot_at_start_of_run(self, bot, executor):
        """Stale bot state from earlier activity must not leak into a run."""
        from testforge.scenarios import ActionType, ExpectCondition, Scenario, Step

        # Leave an unconsumed reply (and a mid-flow state) on the bot
        await bot.send_message("/consent")
        assert bot.state == "profile_sex"

        scenario = Scenario(
            id="test_reset",
            description="Exactly one reply expected to /start",
            steps=[
                Step(
                    action=ActionType.SEND_MESSAGE,
                    text="/start",
                    expect=ExpectCondition(response_count=1, contains="Этот бот"),
                )
            ],
        )

        result = await executor.run(scenario)

        assert result.passed is True
        assert bot.state == "idle"

    @pytest.mark.asyncio
    async def test_result_logs_include_final_summary(self, executor, scenarios_dir):
        """The 'Scenario finished' line is part of result.logs."""
        result = await executor.run(load_scenario(scenarios_dir / "smoke_test.yaml"))

        assert any("Scenario finished: PASSED" in log for log in result.logs)
