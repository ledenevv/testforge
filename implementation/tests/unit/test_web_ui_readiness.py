"""Local UI/profile integration with real SQLite and a substituted beta browser."""

import sqlite3
import time
from contextlib import closing
from threading import Event

import pytest
from fastapi.testclient import TestClient

from testforge import web_beta
from testforge import web_execution
from testforge.web_ui import UI_ORIGIN, create_app


def post(client, route, **values):
    return client.post(
        route,
        data={"csrf_token": client.app.state.csrf_token, **values},
        headers={"Origin": UI_ORIGIN},
        follow_redirects=False,
    )


def attach(client, *, url="https://beta.asktoby.pro", suite="w7-smoke", profile="ask-toby-beta"):
    project = post(client, "/projects", name="Synthetic", url=url)
    assert project.status_code == 303
    result = post(client, f"{project.headers['location']}/attachments", suite_id=suite, profile_id=profile)
    assert result.status_code == 303
    return result.headers["location"]


def wait_status(client, location, status):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        page = client.get(location)
        if f'<span id="run-status">{status}</span>' in page.text:
            return page
        time.sleep(0.02)
    pytest.fail(f"Profile operation did not reach {status}: {page.text}")


def test_preflight_publishes_safe_readiness_without_running_on_get(tmp_path, monkeypatch):
    calls = []

    async def browser(*, expected_account_id, login, record, journal):
        calls.append(login)
        assert expected_account_id == "synthetic-account"
        record("session", "passed", 3, None)

    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "synthetic-account")
    monkeypatch.setattr(web_beta, "run_beta_profile", browser)
    app = create_app(tmp_path / "ui", workspace_root=tmp_path / "workspace")
    with TestClient(app, base_url=UI_ORIGIN) as client:
        selection = attach(client)
        before = client.get(selection)
        assert 'id="profile-readiness">unknown</span>' in before.text
        assert calls == []
        response = post(client, f"{selection}/profile/preflight")
        assert response.status_code == 303
        page = wait_status(client, response.headers["location"], "passed")
        assert "Profile preflight" in page.text
        assert "Repeat" not in page.text
        assert 'id="profile-readiness">ready</span>' in client.get(selection).text
        assert "Checked at" in client.get(selection).text
        assert calls == [False]
        assert post(client, f"{response.headers['location']}/repeat", mode="current").status_code == 422

    with closing(sqlite3.connect(tmp_path / "ui/testforge.sqlite3")) as connection:
        row = connection.execute("SELECT mode, status, reason FROM runs").fetchone()
        assert row == ("profile-preflight", "passed", None)
    assert b"synthetic-account" not in (tmp_path / "ui/testforge.sqlite3").read_bytes()


@pytest.mark.parametrize("code, readiness", [
    ("SESSION_UNAUTHORIZED", "expired/inactive"),
    ("SESSION_INACTIVE", "expired/inactive"),
    ("ACCOUNT_MISMATCH", "wrong-account"),
    ("PROFILE_MISSING", "unknown"),
    ("private account path /secret", "unknown"),
])
def test_failure_projects_only_safe_reason(tmp_path, monkeypatch, code, readiness):
    async def browser(*, record, **options):
        record("session", "blocked", 1, code)
        raise web_beta.BetaRunError(code, blocked=True)

    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "synthetic-account")
    monkeypatch.setattr(web_beta, "run_beta_profile", browser)
    with TestClient(create_app(tmp_path / "ui", workspace_root=tmp_path), base_url=UI_ORIGIN) as client:
        selection = attach(client)
        response = post(client, f"{selection}/profile/preflight")
        assert response.status_code == 303
        page = wait_status(client, response.headers["location"], "blocked")
        assert f'id="profile-readiness">{readiness}</span>' in client.get(selection).text
        if code.startswith("private"):
            assert code not in page.text
            assert code.encode() not in (tmp_path / "ui/testforge.sqlite3").read_bytes()
            assert "check_failed" in page.text
        else:
            assert code in page.text


def test_login_uses_same_slot_as_preflight_and_suite_runs(tmp_path, monkeypatch):
    started, release = Event(), Event()

    async def browser(*, login, record, **options):
        assert login is True
        started.set()
        assert release.wait(5)
        record("session", "passed", 1)

    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "synthetic-account")
    monkeypatch.setattr(web_beta, "run_beta_profile", browser)
    with TestClient(create_app(tmp_path / "ui", workspace_root=tmp_path), base_url=UI_ORIGIN) as client:
        selection = attach(client)
        try:
            response = post(client, f"{selection}/profile/login")
            assert response.status_code == 303
            assert started.wait(5)
            page = client.get(selection)
            assert 'id="profile-readiness">unknown</span>' in page.text
            assert "profile operation is active" in page.text
            assert post(client, f"{selection}/profile/login").status_code == 409
            assert post(client, f"{selection}/profile/preflight").status_code == 409
            assert post(client, f"{selection}/runs", write_confirmation="yes").status_code == 409
        finally:
            release.set()
        wait_status(client, response.headers["location"], "passed")
        assert 'id="profile-readiness">ready</span>' in client.get(selection).text


def test_suite_run_blocks_profile_operation(tmp_path, monkeypatch):
    started, release = Event(), Event()

    async def browser(*, smoke, record, **options):
        assert smoke is True
        started.set()
        assert release.wait(5)
        for phase in ("session", "upload", "review", "chat"):
            record(phase, "passed", 1)

    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "synthetic-account")
    monkeypatch.setattr(web_beta, "run_beta_profile", browser)
    with TestClient(create_app(tmp_path / "ui", workspace_root=tmp_path), base_url=UI_ORIGIN) as client:
        selection = attach(client)
        try:
            response = post(client, f"{selection}/runs", write_confirmation="yes")
            assert response.status_code == 303
            assert started.wait(5)
            assert post(client, f"{selection}/profile/preflight").status_code == 409
            assert post(client, f"{selection}/profile/login").status_code == 409
        finally:
            release.set()
        wait_status(client, response.headers["location"], "passed")


def test_profile_post_requires_csrf_and_current_beta_attachment(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Rejected operation must never reach beta runner")

    monkeypatch.setattr(web_beta, "run_beta_profile", forbidden)
    app = create_app(tmp_path / "ui", workspace_root=tmp_path)
    with TestClient(app, base_url=UI_ORIGIN) as client:
        selection = attach(client)
        assert client.post(f"{selection}/profile/login", headers={"Origin": UI_ORIGIN}).status_code == 403
        assert client.post(f"{selection}/profile/login", data={"csrf_token": app.state.csrf_token},
                           headers={"Origin": "http://attacker.test"}).status_code == 403
        assert post(client, "/projects/1/suites/documents-markers/ask-toby-beta/profile/login").status_code == 404
        assert post(client, f"{selection}/profile/arbitrary").status_code == 422
        with closing(sqlite3.connect(tmp_path / "ui/testforge.sqlite3")) as connection, connection:
            connection.execute("UPDATE products SET origin = 'https://other.example'")
        assert post(client, f"{selection}/profile/login").status_code == 422
        assert "profile-readiness" not in client.get(selection).text


def test_readiness_is_unknown_after_restart_or_configuration_change(tmp_path, monkeypatch):
    async def browser(*, record, **options):
        record("session", "passed", 1)

    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "synthetic-account")
    monkeypatch.setattr(web_beta, "run_beta_profile", browser)
    app = create_app(tmp_path / "ui", workspace_root=tmp_path)
    with TestClient(app, base_url=UI_ORIGIN) as client:
        selection = attach(client)
        response = post(client, f"{selection}/profile/preflight")
        wait_status(client, response.headers["location"], "passed")
        monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "other-account")
        assert 'id="profile-readiness">unknown</span>' in client.get(selection).text
        monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "synthetic-account")
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "other-profile"))
        assert 'id="profile-readiness">unknown</span>' in client.get(selection).text
    with TestClient(app, base_url=UI_ORIGIN) as client:
        assert 'id="profile-readiness">unknown</span>' in client.get(selection).text
        assert "Profile preflight" in client.get("/projects/1").text


@pytest.mark.parametrize("change_configuration", [False, True])
def test_queued_operation_is_not_replayed_or_run_under_changed_configuration(tmp_path, monkeypatch, change_configuration):
    pending = []

    class HeldExecutor:
        def submit(self, function, *args):
            pending.append((function, args))

    def forbidden(*args, **kwargs):
        pytest.fail("Interrupted profile operation must never be replayed")

    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "synthetic-account")
    monkeypatch.setattr(web_beta, "run_beta_profile", forbidden)
    app = create_app(tmp_path / "ui", workspace_root=tmp_path)
    with TestClient(app, base_url=UI_ORIGIN) as client:
        selection = attach(client)
        app.state.run_worker.executor = HeldExecutor()
        response = post(client, f"{selection}/profile/login")
        assert response.status_code == 303
        if change_configuration:
            monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "other-account")
            function, args = pending[0]
            function(*args)
            wait_status(client, response.headers["location"], "interrupted")
    with TestClient(app, base_url=UI_ORIGIN) as client:
        page = wait_status(client, response.headers["location"], "interrupted")
        assert 'id="profile-readiness">unknown</span>' in page.text
        with closing(sqlite3.connect(tmp_path / "ui/testforge.sqlite3")) as connection:
            assert connection.execute("SELECT count(*) FROM runs").fetchone()[0] == 1


def test_untrusted_success_code_cannot_publish_ready(tmp_path, monkeypatch):
    def corrupt(*, run_dir, **options):
        report = run_dir / "result.json"
        report.write_text('{"schema_version":1,"scenario":"web_preflight","overall_status":"passed",'
                          '"steps":[{"name":"session","status":"passed","duration_ms":1,"code":"private"}]}')
        return web_execution.RunOutcome(0, "passed", report, run_dir.name)

    monkeypatch.setattr(web_execution, "run_beta_check", corrupt)
    with TestClient(create_app(tmp_path / "ui", workspace_root=tmp_path), base_url=UI_ORIGIN) as client:
        selection = attach(client)
        response = post(client, f"{selection}/profile/preflight")
        assert response.status_code == 303
        wait_status(client, response.headers["location"], "interrupted")
        assert 'id="profile-readiness">unknown</span>' in client.get(selection).text


def test_profile_worker_error_is_safe_and_releases_the_slot(tmp_path, monkeypatch):
    def broken(**options):
        raise RuntimeError("private account path /secret")

    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "synthetic-account")
    monkeypatch.setattr(web_beta, "run_beta_profile", broken)
    with TestClient(create_app(tmp_path / "ui", workspace_root=tmp_path), base_url=UI_ORIGIN) as client:
        selection = attach(client)
        for _ in range(2):
            response = post(client, f"{selection}/profile/login")
            assert response.status_code == 303
            page = wait_status(client, response.headers["location"], "failed")
            assert "unexpected_error" in page.text
            assert "private account" not in page.text
            assert 'id="profile-readiness">unknown</span>' in client.get(selection).text


def test_interrupted_profile_displays_safe_recovery_reason(tmp_path, monkeypatch):
    def broken(**options):
        raise RuntimeError("private account path /secret")

    monkeypatch.setattr(web_execution, "run_beta_check", broken)
    with TestClient(create_app(tmp_path / "ui", workspace_root=tmp_path), base_url=UI_ORIGIN) as client:
        selection = attach(client)
        response = post(client, f"{selection}/profile/login")
        page = wait_status(client, response.headers["location"], "interrupted")
        assert "worker_error" in page.text
        assert "private account" not in page.text
