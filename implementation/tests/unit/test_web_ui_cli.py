"""CLI behavior for the optional local web UI dependencies."""

import builtins

from typer.testing import CliRunner


def test_cli_help_lists_ui_without_web_ui_dependencies(monkeypatch):
    real_import = builtins.__import__

    def import_without_web_ui_dependencies(name, *args, **kwargs):
        root_name = name.split(".", maxsplit=1)[0]
        if root_name in {"fastapi", "python_multipart", "uvicorn"}:
            raise ModuleNotFoundError(f"No module named '{name}'", name=root_name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_web_ui_dependencies)
    from testforge.cli import app

    result = CliRunner().invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "ui" in result.output


def test_ui_reports_install_command_when_fastapi_is_missing(monkeypatch):
    real_import = builtins.__import__

    def import_without_fastapi(name, *args, **kwargs):
        if name == "testforge.web_ui":
            raise ModuleNotFoundError("No module named 'fastapi'", name="fastapi")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_fastapi)
    from testforge.cli import app

    result = CliRunner().invoke(app, ["ui"])

    assert result.exit_code != 0
    assert "python -m pip install -e './implementation[web-ui]'" in result.output
