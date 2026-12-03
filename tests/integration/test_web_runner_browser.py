import asyncio
import json
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.server import SimpleHTTPRequestHandler
from threading import Thread
from pathlib import Path

import pytest

from testforge.web_suites.models import WebTest
from testforge.web_suites.profiles import WebProfile
from testforge.web_suites.runner import run_tests
from testforge.reporting.agent_actions import AgentActionJournal
from testforge.web_suites.loader import load_suite
import testforge.web_suites.runner as runner_module


class _Server(ThreadingHTTPServer):
    daemon_threads = True


def test_disallowed_redirect_hop_is_blocked_before_destination_request():
    pytest.importorskip("playwright")
    import importlib.metadata

    version = tuple(int(part) for part in importlib.metadata.version("playwright").split(".")[:2])
    if version < (1, 48):
        pytest.skip("Playwright >=1.48 is required")

    denied_requests = []

    class DeniedHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            denied_requests.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    denied = _Server(("127.0.0.1", 0), DeniedHandler)

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{denied.server_port}/denied")
            self.end_headers()

        def log_message(self, *_):
            pass

    redirect = _Server(("127.0.0.1", 0), RedirectHandler)
    servers = [redirect, denied]
    threads = [Thread(target=server.serve_forever, daemon=True) for server in servers]
    for thread in threads:
        thread.start()
    try:
        profile = WebProfile(
            id="redirect-test",
            base_url=f"http://127.0.0.1:{redirect.server_port}",
            allowed_origins=[f"http://127.0.0.1:{redirect.server_port}"],
            allowed_paths=["/redirect"],
        )
        test = WebTest.model_validate({
            "id": "blocked-redirect",
            "title": "Block outside origin redirect",
            "steps": [
                {"action": "goto", "path": "/redirect"},
                {"action": "assert_url", "path": "/redirect"},
            ],
        })

        result = asyncio.run(run_tests(profile, [test]))[0]

        assert result["status"] == "blocked"
        assert result["code"] == "ORIGIN_BLOCKED"
        assert denied_requests == []
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=2)


def test_bad_expected_text_reports_step_and_continues_to_next_test(monkeypatch):
    pytest.importorskip("playwright")
    import importlib.metadata

    if tuple(int(part) for part in importlib.metadata.version("playwright").split(".")[:2]) < (1, 48):
        pytest.skip("Playwright >=1.48 is required")
    demo = Path(__file__).parents[2] / "fixtures" / "web" / "demo"
    handler = partial(SimpleHTTPRequestHandler, directory=str(demo))
    server = _Server(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        profile = WebProfile(
            id="demo", base_url=origin, allowed_origins=[origin], allowed_paths=["/"]
        )
        failed = WebTest.model_validate({
            "id": "wrong-result", "title": "Wrong result", "steps": [
                {"action": "goto", "path": "/"},
                {"action": "fill", "locator": {"kind": "role", "role": "searchbox", "name": "Search"},
                 "value": "TestForge"},
                {"action": "click", "locator": {"kind": "role", "role": "button", "name": "Search"}},
                {"action": "assert_text", "locator": {"kind": "test_id", "value": "result"},
                 "text": "Wrong expected value"},
            ],
        })
        suite = load_suite(Path(__file__).parents[2] / "fixtures" / "web" / "suites" / "demo-search.yml")

        results = asyncio.run(run_tests(profile, [failed, suite.tests[0]]))

        assert results[0]["status"] == "failed"
        assert results[0]["code"] == "ASSERTION_FAILED"
        assert results[0]["steps"][-1]["index"] == 4
        assert results[1]["status"] == "passed"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_step_timeout_is_reported_and_next_test_runs(monkeypatch):
    pytest.importorskip("playwright")
    import importlib.metadata

    if tuple(int(part) for part in importlib.metadata.version("playwright").split(".")[:2]) < (1, 48):
        pytest.skip("Playwright >=1.48 is required")
    monkeypatch.setattr(runner_module, "STEP_TIMEOUT_MS", 1_000)
    demo = Path(__file__).parents[2] / "fixtures" / "web" / "demo"
    server = _Server(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(demo)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        profile = WebProfile(
            id="demo", base_url=origin, allowed_origins=[origin], allowed_paths=["/"]
        )
        timeout_test = WebTest.model_validate({
            "id": "missing-element", "title": "Wait for missing element", "steps": [
                {"action": "goto", "path": "/"},
                {"action": "assert_visible", "locator": {"kind": "text", "value": "never present"}},
            ],
        })
        suite = load_suite(Path(__file__).parents[2] / "fixtures" / "web" / "suites" / "demo-search.yml")

        results = asyncio.run(run_tests(profile, [timeout_test, suite.tests[0]]))

        assert results[0]["code"] == "STEP_TIMEOUT"
        assert results[0]["steps"][-1]["index"] == 2
        assert results[1]["status"] == "passed"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_browser_step_failure_timeout_and_abort_journal_only_safe_metadata(tmp_path, monkeypatch):
    pytest.importorskip("playwright")
    import importlib.metadata

    if tuple(int(part) for part in importlib.metadata.version("playwright").split(".")[:2]) < (1, 48):
        pytest.skip("Playwright >=1.48 is required")
    monkeypatch.setattr(runner_module, "STEP_TIMEOUT_MS", 5_000)
    demo = Path(__file__).parents[2] / "fixtures" / "web" / "demo"
    server = _Server(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(demo)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        profile = WebProfile(id="demo", base_url=origin, allowed_origins=[origin], allowed_paths=["/"])
        failing = WebTest.model_validate({"id": "safe-failure", "title": "Failure", "steps": [
            {"action": "goto", "path": "/"},
            {"action": "fill", "locator": {"kind": "role", "role": "searchbox", "name": "Search"},
             "value": "sensitive marker"},
            {"action": "click", "locator": {"kind": "role", "role": "button", "name": "Search"}},
            {"action": "assert_text", "locator": {"kind": "test_id", "value": "result"},
             "text": "sensitive marker"},
        ]})
        timed = WebTest.model_validate({"id": "safe-timeout", "title": "Timeout", "steps": [
            {"action": "goto", "path": "/"},
            {"action": "assert_visible", "locator": {"kind": "text", "value": "sensitive marker"}},
        ]})
        (tmp_path / "failure").mkdir()
        (tmp_path / "timeout").mkdir()
        failure_journal = AgentActionJournal(tmp_path / "failure", "web")
        timeout_journal = AgentActionJournal(tmp_path / "timeout", "web")
        results = asyncio.run(run_tests(profile, [failing], journal=failure_journal))
        assert results[0]["code"] == "ASSERTION_FAILED"
        failure_raw = failure_journal.path.read_text(encoding="utf-8")
        assert "sensitive marker" not in failure_raw
        failure_rows = [json.loads(line) for line in failure_raw.splitlines()]
        assert any(row["status"] == "failed" and row.get("error_code") == "ASSERTION_FAILED"
                   for row in failure_rows)

        results = asyncio.run(run_tests(profile, [timed], journal=timeout_journal))
        assert results[0]["code"] == "STEP_TIMEOUT"
        timeout_raw = timeout_journal.path.read_text(encoding="utf-8")
        assert "sensitive marker" not in timeout_raw
        timeout_rows = [json.loads(line) for line in timeout_raw.splitlines()]
        assert any(row["status"] == "timeout" and row.get("error_code") == "STEP_TIMEOUT"
                   for row in timeout_rows)

        (tmp_path / "abort").mkdir()
        abort_journal = AgentActionJournal(tmp_path / "abort", "web")
        original_step = runner_module._step

        async def abort_run():
            reached_wait = asyncio.Event()

            async def signal_wait(page, step, selected_profile):
                if step.action == "assert_visible":
                    reached_wait.set()
                await original_step(page, step, selected_profile)

            monkeypatch.setattr(runner_module, "_step", signal_wait)
            task = asyncio.create_task(run_tests(profile, [timed], journal=abort_journal))
            await asyncio.wait_for(reached_wait.wait(), timeout=15)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        asyncio.run(abort_run())
        abort_raw = abort_journal.path.read_text(encoding="utf-8")
        abort_rows = [json.loads(line) for line in abort_raw.splitlines()]
        assert any(row["status"] == "cancelled" and row.get("error_code") == "CANCELLED"
                   for row in abort_rows)
        assert any(row["action_type"] == "goto" and row["status"] == "passed"
                   for row in abort_rows)
        assert "sensitive marker" not in abort_raw
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
