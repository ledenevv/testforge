import hashlib
import json

from pathlib import Path
import pytest

from typer.testing import CliRunner

from testforge.cli import app

runner = CliRunner()


def _suite(suite_id: str, title: str) -> str:
    return f"""schema_version: 1
id: {suite_id}
title: {title}
tests:
  - id: find-page
    title: Find page
    steps:
      - action: goto
        path: /
      - action: assert_text
        locator: {{kind: text, value: Results}}
        text: Results
"""


def test_suite_list_continues_after_bad_file(tmp_path):
    suites = tmp_path / "suites"
    suites.mkdir()
    (suites / "a.yml").write_text(_suite("alpha", "Alpha"), encoding="utf-8")
    (suites / "b.yaml").write_text(_suite("beta", "Beta"), encoding="utf-8")
    (suites / "broken.yml").write_text("tests: [", encoding="utf-8")

    result = runner.invoke(app, ["web", "suite", "list", "--dir", str(suites)])

    assert result.exit_code == 0
    assert "a.yml" in result.stdout and "alpha" in result.stdout and "Alpha" in result.stdout
    assert "b.yaml" in result.stdout and "beta" in result.stdout and "Beta" in result.stdout
    assert "broken.yml" in result.stdout
    assert result.stdout.count("(1 test)") == 2


def test_suite_show_and_validate_reflect_file_edit(tmp_path):
    suite = tmp_path / "alpha.yml"
    suite.write_text(_suite("alpha", "Alpha"), encoding="utf-8")

    shown = runner.invoke(app, ["web", "suite", "show", str(suite)])
    assert shown.exit_code == 0
    assert "find-page" in shown.stdout and "Results" in shown.stdout

    suite.write_text(
        suite.read_text(encoding="utf-8").replace("text: Results", "text: Updated results"),
        encoding="utf-8",
    )
    edited = runner.invoke(app, ["web", "suite", "show", str(suite)])
    valid = runner.invoke(app, ["web", "suite", "validate", str(suite)])

    assert "Updated results" in edited.stdout
    assert valid.exit_code == 0


def test_suite_validate_returns_two_with_field_context(tmp_path):
    suite = tmp_path / "invalid.yml"
    suite.write_text(
        _suite("bad", "Bad").replace("action: goto", "action: unsupported"),
        encoding="utf-8",
    )

    result = runner.invoke(app, ["web", "suite", "validate", str(suite)])

    assert result.exit_code == 2
    assert "invalid.yml" in result.stdout
    assert "action" in result.stdout


def test_web_help_and_suite_commands_do_not_require_beta_target():
    help_result = runner.invoke(app, ["web", "--help"])
    list_result = runner.invoke(app, ["web", "suite", "list", "--dir", "."])

    assert help_result.exit_code == 0
    assert "suite" in help_result.stdout
    assert list_result.exit_code == 0


def test_web_run_rejects_unknown_test_before_browser_import(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    suites = tmp_path / "suites"
    suites.mkdir()
    suite = suites / "demo.yml"
    suite.write_text(_suite("demo", "Demo"), encoding="utf-8")
    profile_dir = tmp_path / "config" / "web" / "profiles"
    profile_dir.mkdir(parents=True)
    (profile_dir / "demo.yml").write_text(
        "id: demo\nbase_url: http://127.0.0.1:8765\n"
        "allowed_origins: [http://127.0.0.1:8765]\nallowed_paths: [/]\n",
        encoding="utf-8",
    )

    result = runner.invoke(
        app, ["web", "run", "--profile", "demo", "--suite", str(suite), "--test", "missing"]
    )

    assert result.exit_code == 2
    assert "missing" in result.stdout
    assert not (tmp_path / "runs").exists()


def test_web_run_hashes_exact_suite_bytes_and_writes_atomic_report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    profile_dir = tmp_path / "config" / "web" / "profiles"
    profile_dir.mkdir(parents=True)
    (profile_dir / "demo.yml").write_text(
        "id: demo\nbase_url: http://127.0.0.1:8765\n"
        "allowed_origins: [http://127.0.0.1:8765]\nallowed_paths: [/]\n",
        encoding="utf-8",
    )
    suite = tmp_path / "demo.yml"
    suite_bytes = _suite("demo", "Demo").encode()
    suite.write_bytes(suite_bytes)
    import testforge.web_suites.runner as runner_module

    async def fake_run(profile, tests, journal=None):
        assert journal is not None
        assert journal.available
        assert journal.path.name == "agent-actions.jsonl"
        assert journal.path.parent.name
        assert profile.id == "demo"
        assert [item.id for item in tests] == ["find-page"]
        return [{"id": "find-page", "status": "passed", "duration_ms": 4,
                 "code": None, "steps": [{"index": 1, "status": "passed",
                 "duration_ms": 2, "code": None}]}]

    monkeypatch.setattr(runner_module, "run_tests", fake_run)
    result = runner.invoke(
        app, ["web", "run", "--profile", "demo", "--suite", str(suite), "--test", "find-page"]
    )

    assert result.exit_code == 0
    report_path = next((tmp_path / "runs" / "web").glob("*/suite-result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["suite_sha256"] == hashlib.sha256(suite_bytes).hexdigest()
    journal_path = report_path.parent / "agent-actions.jsonl"
    assert str(journal_path.relative_to(tmp_path)) in result.stdout
    assert journal_path.is_file()
    assert report["overall_status"] == "passed"
    assert [row["id"] for row in report["tests"]] == ["find-page"]
    assert not list(report_path.parent.glob(".suite-result-*"))


def test_web_run_journals_unexpected_runner_exception_before_reraising(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    profile_dir = tmp_path / "config" / "web" / "profiles"
    profile_dir.mkdir(parents=True)
    (profile_dir / "demo.yml").write_text(
        "id: demo\nbase_url: http://127.0.0.1:8765\n"
        "allowed_origins: [http://127.0.0.1:8765]\nallowed_paths: [/]\n",
        encoding="utf-8",
    )
    suite = tmp_path / "demo.yml"
    suite.write_text(_suite("demo", "Demo"), encoding="utf-8")
    import testforge.web_suites.runner as runner_module

    async def broken_run(_profile, _tests, journal=None):
        raise RuntimeError("sensitive exception detail")

    monkeypatch.setattr(runner_module, "run_tests", broken_run)
    result = runner.invoke(app, ["web", "run", "--profile", "demo", "--suite", str(suite)])

    assert result.exit_code == 1
    journal_path = next((tmp_path / "runs" / "web").glob("*/agent-actions.jsonl"))
    rows = [json.loads(line) for line in journal_path.read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["status"] == "failed"
    assert rows[-1]["error_code"] == "UNEXPECTED_ERROR"
    assert "sensitive exception detail" not in journal_path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("runner_status", "exit_code"),
    [("failed", 1), ("blocked", 2)],
)
def test_web_run_full_suite_dispatches_once_and_maps_result_codes(
    tmp_path, monkeypatch, runner_status, exit_code,
):
    monkeypatch.chdir(tmp_path)
    profile_dir = tmp_path / "config" / "web" / "profiles"
    profile_dir.mkdir(parents=True)
    (profile_dir / "demo.yml").write_text(
        "id: demo\nbase_url: http://127.0.0.1:8765\n"
        "allowed_origins: [http://127.0.0.1:8765]\nallowed_paths: [/]\n",
        encoding="utf-8",
    )
    suite = tmp_path / "demo.yml"
    suite.write_text(
        _suite("demo", "Demo") + "  - id: second\n    title: Second\n    steps:\n"
        "      - action: goto\n        path: /\n"
        "      - action: assert_url\n        path: /\n",
        encoding="utf-8",
    )
    import testforge.web_suites.runner as runner_module

    calls = []

    async def fake_run(profile, tests, journal=None):
        calls.append([item.id for item in tests])
        return [
            {"id": item.id, "status": status, "duration_ms": 1,
             "code": None, "steps": []}
            for item, status in zip(tests, ("passed", runner_status), strict=True)
        ]

    monkeypatch.setattr(runner_module, "run_tests", fake_run)
    result = runner.invoke(app, ["web", "run", "--profile", "demo", "--suite", str(suite)])

    assert result.exit_code == exit_code
    assert calls == [["find-page", "second"]]
    report_path = next((tmp_path / "runs" / "web").glob("*/suite-result.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["overall_status"] == runner_status
    assert [row["id"] for row in report["tests"]] == ["find-page", "second"]
