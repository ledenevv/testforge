import json

from typer.testing import CliRunner

from testforge.cli import app

runner = CliRunner()


def test_web_beta_requires_environment_and_writes_safe_report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("E2E_SESSION_COOKIE", raising=False)
    monkeypatch.delenv("E2E_EXPECTED_ACCOUNT_ID", raising=False)

    result = runner.invoke(app, ["web", "--target", "beta"])

    assert result.exit_code == 2
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["schema_version"] == 1
    assert report["scenario"] == "web_upload_review_chat"
    assert report["overall_status"] == "blocked"
    assert report["steps"][0]["code"] == "missing_session_cookie"
    journal_path = report_path.parent / "agent-actions.jsonl"
    journal_rows = [json.loads(line) for line in journal_path.read_text(encoding="utf-8").splitlines()]
    assert journal_rows[-1]["status"] == "blocked"
    assert journal_rows[-1]["error_code"] == "MISSING_EXPECTED_ACCOUNT_ID"
    assert str(journal_path.relative_to(tmp_path)) in result.stdout
    raw = report_path.read_text(encoding="utf-8")
    assert "E2E_SESSION_COOKIE" not in raw
    assert "E2E_EXPECTED_ACCOUNT_ID" not in raw


def test_web_beta_records_runner_steps_and_passes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("E2E_SESSION_COOKIE", "secret-cookie")
    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "account-123")
    import testforge.web_beta as web_beta

    async def run_beta(*, cookie, expected_account_id, preflight, record, journal=None):
        assert cookie == "secret-cookie"
        assert expected_account_id == "account-123"
        assert preflight is False
        assert journal is not None and journal.available
        for step in ("session", "upload", "review", "chat"):
            record(step, "passed", 12, None)

    monkeypatch.setattr(web_beta, "run_beta", run_beta)

    result = runner.invoke(app, ["web", "--target", "beta"])

    assert result.exit_code == 0
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["overall_status"] == "passed"
    assert report["scenario"] == "web_upload_review_chat"
    assert report["steps"] == [
        {"name": step, "status": "passed", "duration_ms": 12, "code": None}
        for step in ("session", "upload", "review", "chat")
    ]
    assert "secret-cookie" not in report_path.read_text(encoding="utf-8")
    assert str(report_path.relative_to(tmp_path)) in result.stdout
    journal_path = report_path.parent / "agent-actions.jsonl"
    assert journal_path.is_file()
    journal_rows = [json.loads(line) for line in journal_path.read_text(encoding="utf-8").splitlines()]
    assert journal_rows[-1]["action_type"] == "run"
    assert journal_rows[-1]["status"] == "passed"
    assert str(journal_path.relative_to(tmp_path)) in result.stdout


def test_web_beta_incomplete_run_fails(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("E2E_SESSION_COOKIE", "secret-cookie")
    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "account-123")
    import testforge.web_beta as web_beta

    async def run_beta(*, cookie, expected_account_id, preflight, record, journal=None):
        record("session", "passed", 12, None)

    monkeypatch.setattr(web_beta, "run_beta", run_beta)

    result = runner.invoke(app, ["web", "--target", "beta"])

    assert result.exit_code == 1
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["overall_status"] == "failed"
    assert report["steps"][-1]["code"] == "incomplete_run"


def test_web_beta_failed_check_exits_one_and_keeps_only_error_code(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("E2E_SESSION_COOKIE", "secret-cookie")
    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "account-123")
    import testforge.web_beta as web_beta

    async def run_beta(*, cookie, expected_account_id, preflight, record, journal=None):
        record("session", "blocked", 7, "ACCOUNT_MISMATCH")
        raise web_beta.BetaRunError("ACCOUNT_MISMATCH", blocked=True)

    monkeypatch.setattr(web_beta, "run_beta", run_beta)

    result = runner.invoke(app, ["web", "--target", "beta"])

    assert result.exit_code == 2
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    raw = report_path.read_text(encoding="utf-8")
    report = json.loads(raw)
    assert report["overall_status"] == "blocked"
    assert report["steps"][0]["code"] == "ACCOUNT_MISMATCH"
    assert "secret-cookie" not in raw
    assert "account-123" not in raw


def test_web_beta_preflight_is_forwarded_and_reported(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("E2E_SESSION_COOKIE", "secret-cookie")
    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "account-123")
    import testforge.web_beta as web_beta

    async def run_beta(*, cookie, expected_account_id, preflight, record, journal=None):
        assert preflight is True
        record("session", "passed", 4, None)

    monkeypatch.setattr(web_beta, "run_beta", run_beta)

    result = runner.invoke(app, ["web", "--target", "beta", "--preflight"])

    assert result.exit_code == 0
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["scenario"] == "web_preflight"
    assert report["overall_status"] == "passed"


def test_web_beta_login_uses_profile_without_cookie_and_reports_login(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("E2E_SESSION_COOKIE", raising=False)
    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "account-123")
    import testforge.web_beta as web_beta

    async def run_beta_profile(*, expected_account_id, login, record, journal=None):
        assert expected_account_id == "account-123"
        assert login is True
        record("session", "passed", 4, None)

    monkeypatch.setattr(web_beta, "run_beta_profile", run_beta_profile)
    result = runner.invoke(app, ["web", "--target", "beta", "--login"])

    assert result.exit_code == 0
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["scenario"] == "web_login"
    assert report["overall_status"] == "passed"
    assert "account-123" not in report_path.read_text(encoding="utf-8")


def test_web_beta_profile_preflight_requires_explicit_use_profile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("E2E_SESSION_COOKIE", raising=False)
    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "account-123")
    import testforge.web_beta as web_beta

    async def run_beta_profile(*, expected_account_id, login, record, journal=None):
        assert expected_account_id == "account-123"
        assert login is False
        record("session", "passed", 4, None)

    monkeypatch.setattr(web_beta, "run_beta_profile", run_beta_profile)
    result = runner.invoke(
        app, ["web", "--target", "beta", "--preflight", "--use-profile"]
    )

    assert result.exit_code == 0
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["scenario"] == "web_preflight"
    assert report["overall_status"] == "passed"


def test_web_beta_profile_preflight_explains_missing_profile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("E2E_SESSION_COOKIE", raising=False)
    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "account-123")
    import testforge.web_beta as web_beta

    async def run_beta_profile(*, expected_account_id, login, record, journal=None):
        raise web_beta.BetaRunError("PROFILE_MISSING", blocked=True)

    monkeypatch.setattr(web_beta, "run_beta_profile", run_beta_profile)
    result = runner.invoke(
        app, ["web", "--target", "beta", "--preflight", "--use-profile"]
    )

    assert result.exit_code == 2
    assert "testforge web --target beta --login" in result.stdout
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["overall_status"] == "blocked"
    assert report["steps"][-1]["code"] == "PROFILE_MISSING"
    assert "account-123" not in report_path.read_text(encoding="utf-8")


def test_web_beta_use_profile_runs_full_smoke_and_reports_all_phases(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("E2E_SESSION_COOKIE", raising=False)
    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "account-123")
    import testforge.web_beta as web_beta
    import testforge.web_cli as web_cli

    def run_without_windows_self_pipe(coroutine):
        try:
            coroutine.send(None)
        except StopIteration as finished:
            return finished.value
        raise AssertionError("CLI profile fake unexpectedly yielded")

    monkeypatch.setattr(web_cli.asyncio, "run", run_without_windows_self_pipe)

    async def run_beta_profile(*, expected_account_id, login, record, journal=None, smoke=False):
        assert expected_account_id == "account-123"
        assert login is False
        assert smoke is True
        for step in ("session", "upload", "review", "chat"):
            record(step, "passed", 12, None)

    monkeypatch.setattr(web_beta, "run_beta_profile", run_beta_profile)
    result = runner.invoke(app, ["web", "--target", "beta", "--use-profile"])

    assert result.exit_code == 0
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["scenario"] == "web_upload_review_chat"
    assert report["overall_status"] == "passed"
    assert [step["name"] for step in report["steps"]] == ["session", "upload", "review", "chat"]
    assert "account-123" not in report_path.read_text(encoding="utf-8")
