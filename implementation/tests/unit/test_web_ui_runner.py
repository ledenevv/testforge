"""Offline launch checks through the dashboard and the shared execution service."""

import hashlib
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient
from testforge.web_ui import UI_ORIGIN, create_app

from testforge import web_execution
from testforge.web_suites import runner


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    for relative in ("fixtures/web/suites/demo-search.yml", "config/web/profiles/demo.yml"):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(relative).read_bytes())
    return root


def post(client, route, **values):
    return client.post(
        route,
        data={"csrf_token": client.app.state.csrf_token, **values},
        headers={"Origin": UI_ORIGIN},
        follow_redirects=False,
    )


def attach(
    client,
    *,
    name="Original",
    url="http://127.0.0.1:8765/start",
    suite="demo-search",
    profile="demo",
):
    project = post(client, "/projects", name=name, url=url)
    assert project.status_code == 303
    attached = post(
        client, f"{project.headers['location']}/attachments", suite_id=suite, profile_id=profile
    )
    assert attached.status_code == 303
    return attached.headers["location"]


def rows(data_dir):
    with closing(sqlite3.connect(data_dir / "testforge.sqlite3")) as connection:
        connection.row_factory = sqlite3.Row
        return connection.execute("SELECT * FROM runs ORDER BY rowid").fetchall()


def wait_for_status(client, location, status):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        page = client.get(location)
        if f'<span id="run-status">{status}</span>' in page.text:
            return page
        time.sleep(0.02)
    pytest.fail(f"Run did not reach {status}: {page.text}")


def test_concurrent_posts_claim_once_and_run_the_frozen_selection(tmp_path, workspace, monkeypatch):
    data_dir = tmp_path / "ui"
    suite_path = workspace / "fixtures/web/suites/demo-search.yml"
    expected_hash = hashlib.sha256(suite_path.read_bytes()).hexdigest()
    started, release = Event(), Event()
    written, return_outcome = Event(), Event()
    calls = []
    run_web_suite = web_execution.run_web_suite

    async def fake_browser(profile, tests, *, journal):
        calls.append([test.id for test in tests])
        (row,) = rows(data_dir)
        assert row["status"] == "running"
        assert row["artifact_id"] == journal.path.parent.name
        started.set()
        assert release.wait(5)
        return [
            {
                "id": test.id,
                "status": "passed",
                "duration_ms": 1,
                "code": None,
                "steps": [
                    {"index": i, "status": "passed", "duration_ms": 1, "code": None}
                    for i in range(1, len(test.steps) + 1)
                ],
            }
            for test in tests
        ]

    def wait_after_report(*args, **kwargs):
        outcome = run_web_suite(*args, **kwargs)
        assert outcome.report_path.is_file()
        written.set()
        assert return_outcome.wait(5)
        return outcome

    monkeypatch.setattr(runner, "run_tests", fake_browser)
    monkeypatch.setattr(web_execution, "run_web_suite", wait_after_report)
    app = create_app(data_dir, workspace_root=workspace)
    with TestClient(app, base_url=UI_ORIGIN) as client:
        selection = attach(client)
        route = f"{selection}/runs"
        barrier = Barrier(2, timeout=5)

        def launch():
            barrier.wait()
            return post(client, route, test_id="search-is-visible")

        try:
            with ThreadPoolExecutor(max_workers=2) as requests:
                responses = list(requests.map(lambda _: launch(), range(2)))
            assert sorted(response.status_code for response in responses) == [303, 409]
            assert started.wait(5)
            location = next(
                response.headers["location"]
                for response in responses
                if response.status_code == 303
            )
            assert "running" in client.get(location).text
            suite_path.write_bytes(b"new invalid version")
            assert post(client, "/projects/1/rename", name="Renamed").status_code == 303
            release.set()
            assert written.wait(5)
            assert '<span id="run-status">running</span>' in client.get(location).text
        finally:
            release.set()
            return_outcome.set()
        page = wait_for_status(client, location, "passed")
        assert "Original" in page.text
        assert str(tmp_path) not in page.text
        assert post(client, route).status_code == 422

    (row,) = rows(data_dir)
    assert row["suite_sha256"] == expected_hash
    assert row["test_id"] == "search-is-visible"
    assert calls == [["search-is-visible"]]
    assert len(list((workspace / "runs/web").iterdir())) == 1


@pytest.mark.parametrize("report", [None, "{", '{"schema_version":1,"overall_status":"passed"}'])
def test_invalid_report_interrupts_even_after_runner_claims_success(
    tmp_path, workspace, monkeypatch, report
):
    def fake_run(profile, suite, *, run_dir, **options):
        path = run_dir / "suite-result.json"
        if report is not None:
            path.write_text(report, encoding="utf-8")
        return web_execution.RunOutcome(0, "passed", path, run_dir.name)

    monkeypatch.setattr(web_execution, "run_web_suite", fake_run)
    app = create_app(tmp_path / "ui", workspace_root=workspace)
    with TestClient(app, base_url=UI_ORIGIN) as client:
        route = f"{attach(client)}/runs"
        for _ in range(2):
            launched = post(client, route)
            assert launched.status_code == 303
            page = wait_for_status(client, launched.headers["location"], "interrupted")
            assert "report_unverified" in page.text


def test_runner_exception_releases_slot_without_exposing_exception(
    tmp_path, workspace, monkeypatch
):
    def fake_run(*args, **kwargs):
        raise RuntimeError("private error details")

    monkeypatch.setattr(web_execution, "run_web_suite", fake_run)
    app = create_app(tmp_path / "ui", workspace_root=workspace)
    with TestClient(app, base_url=UI_ORIGIN) as client:
        route = f"{attach(client)}/runs"
        for _ in range(2):
            launched = post(client, route)
            assert launched.status_code == 303
            page = wait_for_status(client, launched.headers["location"], "interrupted")
            assert "worker_error" in page.text
            assert "private error details" not in page.text


@pytest.mark.parametrize("status", ["queued", "running"])
def test_restart_interrupts_unfinished_runs_without_replay(
    tmp_path, workspace, monkeypatch, status
):
    data_dir = tmp_path / "ui"
    calls = []

    def fake_run(profile, suite, *, run_dir, **options):
        calls.append(run_dir.name)
        raise RuntimeError("stop")

    monkeypatch.setattr(web_execution, "run_web_suite", fake_run)
    app = create_app(data_dir, workspace_root=workspace)
    with TestClient(app, base_url=UI_ORIGIN) as client:
        route = f"{attach(client)}/runs"
        for _ in range(2):
            launched = post(client, route)
            assert launched.status_code == 303
            wait_for_status(client, launched.headers["location"], "interrupted")

    with closing(sqlite3.connect(data_dir / "testforge.sqlite3")) as connection, connection:
        connection.execute("UPDATE runs SET status = ? WHERE artifact_id = ?", (status, calls[0]))
    old_dir = workspace / "runs/web" / calls[0]
    (old_dir / "agent-actions.jsonl").write_text("{}\n", encoding="utf-8")

    restarted_app = create_app(data_dir, workspace_root=workspace)
    with TestClient(restarted_app, base_url=UI_ORIGIN) as restarted:
        assert (
            "process_interrupted"
            in wait_for_status(restarted, f"/runs/{calls[0]}", "interrupted").text
        )
        assert post(restarted, route).status_code == 303

    assert len(calls) == 3
    assert (old_dir / "agent-actions.jsonl").read_text(encoding="utf-8") == "{}\n"


def test_beta_write_requires_confirmation_and_preserves_service_guard(
    tmp_path, workspace, monkeypatch
):
    from testforge import web_beta

    def unexpected_browser(**options):
        pytest.fail("Missing expected account must block the beta capability")

    monkeypatch.delenv("E2E_EXPECTED_ACCOUNT_ID", raising=False)
    monkeypatch.setattr(web_beta, "run_beta_profile", unexpected_browser)
    data_dir = tmp_path / "ui"
    with TestClient(create_app(data_dir, workspace_root=workspace), base_url=UI_ORIGIN) as client:
        path = attach(
            client, url="https://beta.asktoby.pro", suite="w7-smoke", profile="ask-toby-beta"
        )
        route = f"{path}/runs"
        assert post(client, route).status_code == 422
        assert post(client, route, test_id="session", write_confirmation="yes").status_code == 422
        assert client.post(route, data={"write_confirmation": "yes"}).status_code == 403
        assert not (workspace / "runs").exists()
        launched = post(client, route, write_confirmation="yes")
        assert launched.status_code == 303
        wait_for_status(client, launched.headers["location"], "blocked")

    (row,) = rows(data_dir)
    assert row["mode"] == "beta"
    assert row["suite_sha256"] is None
