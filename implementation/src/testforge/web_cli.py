"""CLI and safe report output for the beta web smoke check."""

import asyncio
from pathlib import Path
from typing import Annotated

import typer

from testforge.web_execution import WebSelectionError, run_beta_check, run_web_suite
from testforge.web_suites.loader import SuiteLoadError, load_suite, load_suite_bytes
from testforge.web_suites.models import WebSuite
from testforge.web_suites.profiles import ProfileLoadError, load_named_profile
from testforge.web_suites.manual_case import (
    ManualCaseError,
    generate_manual_case,
    load_llm_config,
    save_manual_case,
)

web_app = typer.Typer(name="web", help="Run a supported web check.", add_completion=False)
suite_app = typer.Typer(
    name="suite", help="Inspect and validate web test suites.", add_completion=False
)
case_app = typer.Typer(name="case", help="Draft editable manual test cases.", add_completion=False)
web_app.add_typer(suite_app)
web_app.add_typer(case_app)


def _show_run_notice(kind: str, detail: object) -> None:
    if kind == "journal":
        typer.echo(f"Action journal: {detail}")
    elif kind == "warning":
        typer.echo(str(detail))
    elif kind == "login_start":
        typer.echo("Opening dedicated beta browser; sign in manually to the expected account.")
    elif kind == "account_blocked":
        typer.echo(f"Beta run blocked: {detail}.")
    elif kind == "profile_sign_in":
        typer.echo("Beta profile needs sign-in. Run: testforge web --target beta --login")


@case_app.command("generate")
def case_generate(
    prompt: Annotated[str, typer.Option("--prompt")],
    out: Annotated[Path, typer.Option("--out")],
    config: Annotated[Path | None, typer.Option("--config")] = None,
) -> None:
    """Generate an editable ManualCase v1 YAML draft from text."""
    if out.exists() or out.is_symlink():
        typer.echo("Output path already exists; choose a new path.")
        raise typer.Exit(2)
    try:
        llm_config = load_llm_config(config)
        if llm_config.provider != "deepseek":
            raise ManualCaseError("W4a requires the DeepSeek provider.")
        from testforge.providers.deepseek import DeepSeekProvider

        provider = DeepSeekProvider(llm_config)
        case = asyncio.run(generate_manual_case(
            prompt,
            provider,
            request_timeout_sec=llm_config.timeout_sec,
            max_tokens=llm_config.max_tokens,
        ))
        save_manual_case(case, out)
    except ManualCaseError as exc:
        typer.echo(str(exc))
        raise typer.Exit(2) from exc
    except Exception:
        typer.echo("Could not generate the manual case.")
        raise typer.Exit(2)
    typer.echo(f"ManualCase draft saved: {out}")
    if case.needs_review:
        typer.echo("Needs review:")
        for item in case.needs_review:
            typer.echo(f"- {item}")


@web_app.callback(invoke_without_command=True)
def web(
    ctx: typer.Context,
    target: Annotated[str | None, typer.Option("--target", help="Supported target: beta")] = None,
    preflight: Annotated[
        bool, typer.Option("--preflight", help="Run preflight checks only")
    ] = False,
    login: Annotated[bool, typer.Option("--login", help="Open beta sign-in in a dedicated browser profile")] = False,
    use_profile: Annotated[
        bool, typer.Option("--use-profile", help="Use the dedicated browser profile")
    ] = False,
    suite: Annotated[
        str | None, typer.Option("--suite", help="Run a supported profile suite")
    ] = None,
) -> None:
    """Run the beta browser check and save an allowlisted result report."""
    if ctx.invoked_subcommand is not None:
        if suite is not None:
            typer.echo("--suite can only be used with the beta browser check.")
            raise typer.Exit(2)
        return
    if target != "beta":
        if target is None:
            typer.echo("Missing required option --target for the beta web check.")
        else:
            typer.echo("Unsupported web target. Supported target: beta.")
        raise typer.Exit(2)
    try:
        outcome = run_beta_check(
            suite=suite, use_profile=use_profile, preflight=preflight, login=login,
            notify=_show_run_notice,
        )
    except WebSelectionError as exc:
        typer.echo(str(exc))
        raise typer.Exit(2) from exc
    typer.echo(f"Web beta {outcome.terminal_status}. Report: {outcome.report_path}")
    raise typer.Exit(outcome.exit_code)


def _show_suite(suite: WebSuite) -> None:
    typer.echo(f"{suite.id}: {suite.title}")
    for test in suite.tests:
        typer.echo(f"  {test.id}: {test.title}")
        for index, step in enumerate(test.steps, start=1):
            fields = step.model_dump(exclude={"action"}, exclude_none=True)
            typer.echo(f"    {index}. {step.action}")
            for name, value in fields.items():
                typer.echo(f"       {name}: {value}")


@suite_app.command("list")
def suite_list(
    directory: Annotated[Path, typer.Option("--dir", help="Directory containing suite YAML files")],
) -> None:
    """List YAML suites and report invalid files individually."""
    if not directory.is_dir():
        typer.echo(f"Suite directory not found: {directory}")
        raise typer.Exit(2)
    files = sorted((*directory.glob("*.yml"), *directory.glob("*.yaml")))
    if not files:
        typer.echo("No suite YAML files found.")
        return
    for path in files:
        try:
            suite = load_suite(path)
        except SuiteLoadError as exc:
            typer.echo(f"{path.name}: invalid: {exc}")
            continue
        count = len(suite.tests)
        label = "test" if count == 1 else "tests"
        typer.echo(f"{path.name}: {suite.id} | {suite.title} ({count} {label})")


@suite_app.command("show")
def suite_show(path: Path) -> None:
    """Show a suite's tests, actions, locators, and expectations."""
    try:
        suite = load_suite(path)
    except SuiteLoadError as exc:
        typer.echo(str(exc))
        raise typer.Exit(2) from exc
    _show_suite(suite)


@suite_app.command("validate")
def suite_validate(path: Path) -> None:
    """Validate a suite YAML file."""
    try:
        suite = load_suite(path)
    except SuiteLoadError as exc:
        typer.echo(str(exc))
        raise typer.Exit(2) from exc
    typer.echo(f"Valid suite {suite.id}: {suite.title} ({len(suite.tests)} tests)")


@web_app.command("run")
def web_run(
    profile: Annotated[str, typer.Option("--profile")],
    suite: Annotated[Path, typer.Option("--suite")],
    test_id: Annotated[str | None, typer.Option("--test")] = None,
) -> None:
    """Run a saved suite in isolated browser contexts."""
    try:
        web_profile = load_named_profile(profile)
    except ProfileLoadError as exc:
        typer.echo(str(exc))
        raise typer.Exit(2) from exc
    try:
        suite_bytes = suite.read_bytes()
        loaded_suite = load_suite_bytes(suite_bytes, suite)
    except (OSError, SuiteLoadError) as exc:
        typer.echo(str(exc))
        raise typer.Exit(2) from exc
    try:
        outcome = run_web_suite(
            web_profile, loaded_suite, suite_bytes=suite_bytes,
            test_id=test_id, notify=_show_run_notice,
        )
    except WebSelectionError as exc:
        typer.echo(str(exc))
        raise typer.Exit(2) from exc
    typer.echo(f"Web suite {outcome.terminal_status}. Report: {outcome.report_path}")
    if outcome.needs_chromium:
        typer.echo("Prepare Chromium with: pip install 'testforge[web]' && playwright install chromium")
    raise typer.Exit(outcome.exit_code)
