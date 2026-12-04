"""CLI and safe report output for the beta web smoke check."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
from typing import Annotated, Any

import typer

from testforge.reporting import RunStore
from testforge.reporting.agent_actions import AgentActionJournal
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
_KNOWN_CODES = {
    "missing_session_cookie",
    "missing_expected_account_id",
    "MISSING_CREDENTIALS",
    "ACCOUNT_IN_USE",
    "ACCOUNT_LOCK_UNAVAILABLE",
    "TEST_ACCOUNT_ID_REQUIRED",
    "TEST_ACCOUNT_ID_INVALID",
    "PLAYWRIGHT_UNAVAILABLE",
    "BROWSER_SETUP_FAILED",
    "PROFILE_UNAVAILABLE",
    "PROFILE_MISSING",
    "LOGIN_WINDOW_CLOSED",
    "LOGIN_TIMEOUT",
    "RATE_LIMITED",
    "SESSION_UNAUTHORIZED",
    "SESSION_UNAVAILABLE",
    "SESSION_INVALID",
    "SESSION_INACTIVE",
    "ACCOUNT_MISMATCH",
    "REVIEW_ROUTE_INVALID",
    "ORIGIN_BLOCKED",
    "CHAT_SUBMISSION_FAILED",
    "CHAT_REPLY_ID_MISSING",
    "CHAT_REPLY_INVALID",
    "CHAT_REPLY_UNAVAILABLE",
    "CHAT_REPLY_FAILED",
    "CHAT_REPLY_TIMEOUT",
    "ALT_ANSWER_INVALID",
    "DISCLAIMER_MISSING",
    "ARCHIVE_FAILED",
    "MARKERS_FAILED",
    "CHAT_HISTORY_FAILED",
    "FAMILY_FAILED",
    "PROFILE_MEMORY_FAILED",
    "REGRESSION_FAMILY_UNAVAILABLE",
    "UPLOAD_RESPONSE_INVALID",
    "REVIEW_IDENTITY_MISMATCH",
    "UNSUPPORTED_SUITE",
    "SESSION_FAILED",
    "UPLOAD_FAILED",
    "REVIEW_FAILED",
    "CHAT_FAILED",
    "unexpected_error",
    "check_failed",
    "incomplete_run",
}
_KNOWN_STEPS = {"environment", "beta_run", "session", "upload", "review", "chat"}
_SUITES = {
    "documents-markers": ("web_documents_markers", ["session", "upload", "review", "archive", "markers"]),
    "web-regression": ("web_regression", ["session", "chat_history", "family", "profile_memory"]),
}
_KNOWN_STEPS.update(*(set(phases) for _, phases in _SUITES.values()))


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


def _safe_code(value: str | None) -> str | None:
    if value is None:
        return None
    return value if value in _KNOWN_CODES else "check_failed"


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
    if login and (preflight or use_profile):
        typer.echo("Use --login alone, or --preflight --use-profile for preflight.")
        raise typer.Exit(2)
    if suite is not None:
        if suite not in _SUITES:
            typer.echo("Unsupported suite. Supported suites: documents-markers, web-regression.")
            raise typer.Exit(2)
        if not use_profile or login or preflight:
            typer.echo("--suite requires --use-profile and cannot be combined with --login or --preflight.")
            raise typer.Exit(2)

    run_dir = RunStore(Path("runs") / "web").create_run()
    steps: list[dict[str, Any]] = []
    report_path = run_dir / "result.json"
    journal = AgentActionJournal(run_dir, "web", warn=typer.echo)
    run_span = journal.start("run", test_id="web-beta")
    if journal.available:
        typer.echo(f"Action journal: {journal.path}")

    def record(name: str, status: str, duration_ms: int, code: str | None = None) -> None:
        safe_name = name if name in _KNOWN_STEPS else "beta_run"
        safe_status = status if status in {"passed", "failed", "blocked"} else "failed"
        steps.append(
            {
                "name": safe_name,
                "status": safe_status,
                "duration_ms": max(0, int(duration_ms)),
                "code": _safe_code(code),
            }
        )

    cookie = os.getenv("E2E_SESSION_COOKIE")
    account_id = os.getenv("E2E_EXPECTED_ACCOUNT_ID")
    missing = []
    profile_mode = login or use_profile
    if not profile_mode and not cookie:
        missing.append("missing_session_cookie")
    if not account_id:
        missing.append("missing_expected_account_id")

    exit_code = 0
    overall = "passed"
    if missing:
        for code in missing:
            record("environment", "blocked", 0, code)
        overall = "blocked"
        exit_code = 2
    else:
        try:
            from testforge.web_beta import BetaRunError, run_beta, run_beta_profile
        except Exception:
            overall = "failed"
            record("beta_run", "failed", 0, "unexpected_error")
            exit_code = 1
        else:
            try:
                if login:
                    typer.echo(
                        "Opening dedicated beta browser; sign in manually to the expected account."
                    )
                try:
                    if profile_mode:
                        profile_options = {
                            "expected_account_id": account_id,
                            "login": login,
                            "record": record,
                            "journal": journal,
                        }
                        if use_profile and not preflight:
                            profile_options["smoke"] = True
                        if suite is not None:
                            profile_options["suite"] = suite
                        profile_run = run_beta_profile(**profile_options)
                    else:
                        profile_run = run_beta(
                            cookie=cookie,
                            expected_account_id=account_id,
                            preflight=preflight,
                            record=record,
                            journal=journal,
                        )
                    asyncio.run(profile_run)
                except (KeyboardInterrupt, asyncio.CancelledError):
                    run_span.finish("cancelled", error_code="CANCELLED")
                    raise
            except BetaRunError as exc:
                overall = "blocked" if exc.blocked else "failed"
                if exc.code in {
                    "ACCOUNT_IN_USE", "ACCOUNT_LOCK_UNAVAILABLE",
                    "TEST_ACCOUNT_ID_REQUIRED", "TEST_ACCOUNT_ID_INVALID",
                }:
                    typer.echo(f"Beta run blocked: {exc.code}.")
                if not steps or steps[-1]["status"] != overall:
                    record("beta_run", overall, 0, exc.code)
                exit_code = 2 if exc.blocked else 1
                if use_profile and exc.code in {
                    "PROFILE_MISSING", "SESSION_UNAUTHORIZED", "SESSION_INACTIVE"
                }:
                    typer.echo("Beta profile needs sign-in. Run: testforge web --target beta --login")
            except Exception:
                overall = "failed"
                record("beta_run", "failed", 0, "unexpected_error")
                exit_code = 1
            else:
                required = (
                    ["session"] if preflight or login else _SUITES.get(
                        suite, ("web_upload_review_chat", ["session", "upload", "review", "chat"])
                    )[1]
                )
                if [(step["name"], step["status"]) for step in steps] != [
                    (name, "passed") for name in required
                ]:
                    overall = "failed"
                    record("beta_run", "failed", 0, "incomplete_run")
                    exit_code = 1

    report = {
        "schema_version": 1,
        "scenario": (
            "web_login" if login else "web_preflight" if preflight else {
                suite: metadata[0] for suite, metadata in _SUITES.items()
            }.get(suite, "web_upload_review_chat")
        ),
        "overall_status": overall,
        "steps": steps,
    }
    error_code = next((step["code"] for step in reversed(steps) if step["code"]), None)
    error_code = {
        "missing_session_cookie": "MISSING_SESSION_COOKIE",
        "missing_expected_account_id": "MISSING_EXPECTED_ACCOUNT_ID",
    }.get(error_code, error_code)
    run_span.finish("blocked" if overall == "blocked" else overall, error_code=error_code)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    typer.echo(f"Web beta {overall}. Report: {report_path}")
    raise typer.Exit(exit_code)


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
    selected = loaded_suite.tests
    if test_id is not None:
        selected = [item for item in selected if item.id == test_id]
        if not selected:
            typer.echo(f"Unknown test ID: {test_id}")
            raise typer.Exit(2)

    from testforge.web_suites.results import write_suite_result
    from testforge.web_suites.runner import run_tests

    run_dir = RunStore(Path("runs") / "web").create_run()
    journal = AgentActionJournal(run_dir, "web", warn=typer.echo)
    run_span = journal.start("run", test_id=loaded_suite.id)
    if journal.available:
        typer.echo(f"Action journal: {journal.path}")
    try:
        results = asyncio.run(run_tests(web_profile, selected, journal=journal))
    except (KeyboardInterrupt, asyncio.CancelledError):
        run_span.finish("cancelled", error_code="CANCELLED")
        raise
    except TimeoutError:
        run_span.finish("timeout", error_code="TIMEOUT")
        raise
    except Exception:
        run_span.finish("failed", error_code="UNEXPECTED_ERROR")
        raise
    statuses = {result["status"] for result in results}
    overall = "blocked" if "blocked" in statuses else "failed" if "failed" in statuses else "passed"
    report = {
        "schema_version": 1,
        "suite_id": loaded_suite.id,
        "suite_sha256": hashlib.sha256(suite_bytes).hexdigest(),
        "profile": web_profile.id,
        "overall_status": overall,
        "tests": results,
    }
    error_code = next(
        (result["code"] for result in results
         if result["status"] == overall and result["code"]),
        None,
    )
    run_span.finish("blocked" if overall == "blocked" else overall, error_code=error_code)
    report_path = write_suite_result(run_dir, report)
    typer.echo(f"Web suite {overall}. Report: {report_path}")
    if any(result["code"] in {
        "PLAYWRIGHT_UNAVAILABLE", "PLAYWRIGHT_VERSION_UNSUPPORTED", "BROWSER_SETUP_FAILED"
    } for result in results):
        typer.echo("Prepare Chromium with: pip install 'testforge[web]' && playwright install chromium")
    raise typer.Exit({"passed": 0, "failed": 1, "blocked": 2}[overall])
