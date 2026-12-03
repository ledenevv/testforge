"""Execute a validated web suite in isolated Chromium contexts."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from urllib.parse import urlsplit

from testforge.reporting.agent_actions import AgentActionJournal
from testforge.web_suites.models import Locator, WebStep, WebTest
from testforge.web_suites.profiles import WebProfile

STEP_TIMEOUT_MS = 10_000
TEST_TIMEOUT_MS = 30_000


class BrowserBlocked(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class PolicyBlocked(BrowserBlocked):
    pass


def _origin(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    return f"{parsed.scheme}://{host}" + (
        f":{parsed.port}" if parsed.port is not None else ""
    )


def _allowed_navigation(url: str, profile: WebProfile) -> bool:
    try:
        parsed = urlsplit(url)
        return (
            _origin(url) in profile.allowed_origins
            and parsed.path in profile.allowed_paths
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


def _locator(page, locator: Locator):
    if locator.kind == "role":
        return page.get_by_role(locator.role, name=locator.name, exact=True)
    if locator.kind == "label":
        return page.get_by_label(locator.value, exact=True)
    if locator.kind == "test_id":
        return page.get_by_test_id(locator.value)
    return page.get_by_text(locator.value, exact=True)


async def _step(page, step: WebStep, profile: WebProfile) -> None:
    if step.action == "goto":
        url = profile.base_url + step.path
        if not _allowed_navigation(url, profile):
            raise PolicyBlocked("PATH_BLOCKED")
        await page.goto(url, wait_until="domcontentloaded", timeout=STEP_TIMEOUT_MS)
    elif step.action == "click":
        await _locator(page, step.locator).click(timeout=STEP_TIMEOUT_MS)
    elif step.action == "fill":
        await _locator(page, step.locator).fill(step.value, timeout=STEP_TIMEOUT_MS)
    elif step.action == "assert_visible":
        await _locator(page, step.locator).wait_for(state="visible", timeout=STEP_TIMEOUT_MS)
    elif step.action == "assert_text":
        target = _locator(page, step.locator)
        await target.wait_for(state="visible", timeout=STEP_TIMEOUT_MS)
        if await target.inner_text(timeout=STEP_TIMEOUT_MS) != step.text:
            raise AssertionError
    elif step.action == "assert_url":
        expected = profile.base_url + step.path
        if not _allowed_navigation(expected, profile):
            raise PolicyBlocked("PATH_BLOCKED")
        await page.wait_for_url(expected, timeout=STEP_TIMEOUT_MS)


async def _run_test(playwright, profile: WebProfile, test: WebTest, journal: AgentActionJournal | None = None) -> dict:
    started = time.monotonic()
    steps = []
    browser = None
    context = None
    overall = "passed"
    failure_code = None
    try:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(service_workers="block")
        page = await context.new_page()
        session = await context.new_cdp_session(page)

        policy_blocked = []

        async def pause_request(event):
            request_id = event["requestId"]
            url = event["request"]["url"]
            is_document = event["resourceType"] == "Document"
            allowed = (
                _allowed_navigation(url, profile)
                if is_document
                else _origin(url) in profile.allowed_origins
            )
            if not allowed:
                await session.send(
                    "Fetch.failRequest", {"requestId": request_id, "errorReason": "BlockedByClient"}
                )
                policy_blocked.append(True)
            else:
                await session.send("Fetch.continueRequest", {"requestId": request_id})

        session.on("Fetch.requestPaused", pause_request)
        await session.send("Fetch.enable", {})
        test_deadline = time.monotonic() + TEST_TIMEOUT_MS / 1000
        for index, step in enumerate(test.steps, start=1):
            step_started = time.monotonic()
            remaining = test_deadline - step_started
            if remaining <= 0:
                steps.append({"index": index, "status": "failed", "duration_ms": _ms(step_started), "code": "TEST_TIMEOUT"})
                overall, failure_code = "failed", "TEST_TIMEOUT"
                break
            span = journal.start(step.action, test_id=test.id, step=index) if journal else None
            try:
                async with asyncio.timeout(min(STEP_TIMEOUT_MS / 1000, remaining)):
                    await _step(page, step, profile)
                if policy_blocked:
                    raise PolicyBlocked("ORIGIN_BLOCKED")
            except PolicyBlocked as exc:
                if span:
                    span.finish("failed", error_code=exc.code)
                steps.append({"index": index, "status": "blocked", "duration_ms": _ms(step_started), "code": exc.code})
                overall, failure_code = "blocked", exc.code
                break
            except AssertionError:
                if span:
                    span.finish("failed", error_code="ASSERTION_FAILED")
                steps.append({"index": index, "status": "failed", "duration_ms": _ms(step_started), "code": "ASSERTION_FAILED"})
                overall, failure_code = "failed", "ASSERTION_FAILED"
                break
            except TimeoutError:
                code = "TEST_TIMEOUT" if time.monotonic() >= test_deadline else "STEP_TIMEOUT"
                if span:
                    span.finish("timeout", error_code=code)
                steps.append({"index": index, "status": "failed", "duration_ms": _ms(step_started), "code": code})
                overall, failure_code = "failed", code
                break
            except asyncio.CancelledError:
                if span:
                    span.finish("cancelled", error_code="CANCELLED")
                raise
            except Exception as exc:
                if type(exc).__name__ == "TimeoutError":
                    code = "TEST_TIMEOUT" if time.monotonic() >= test_deadline else "STEP_TIMEOUT"
                    if span:
                        span.finish("timeout", error_code=code)
                    steps.append({"index": index, "status": "failed", "duration_ms": _ms(step_started), "code": code})
                    overall, failure_code = "failed", code
                    break
                code = "ORIGIN_BLOCKED" if policy_blocked else "STEP_FAILED"
                status = "blocked" if code == "ORIGIN_BLOCKED" else "failed"
                if span:
                    span.finish("failed", error_code=code)
                steps.append({"index": index, "status": status, "duration_ms": _ms(step_started), "code": code})
                overall, failure_code = status, code
                break
            else:
                if span:
                    span.finish("passed")
                steps.append({"index": index, "status": "passed", "duration_ms": _ms(step_started), "code": None})
    except BrowserBlocked as exc:
        overall, failure_code = "blocked", exc.code
    except Exception:
        overall, failure_code = "blocked", "BROWSER_SETUP_FAILED"
    finally:
        if context is not None:
            try:
                await context.close()
            except Exception:
                pass
        if browser is not None:
            try:
                await browser.close()
            except Exception:
                pass
    return {
        "id": test.id,
        "status": overall,
        "duration_ms": _ms(started),
        "code": failure_code,
        "steps": steps,
    }


def _ms(started: float) -> int:
    return max(0, int((time.monotonic() - started) * 1000))


async def run_tests(
    profile: WebProfile,
    tests: list[WebTest],
    on_result: Callable | None = None,
    *,
    journal: AgentActionJournal | None = None,
) -> list[dict]:
    if not tests:
        return []
    try:
        from playwright.async_api import async_playwright
        from importlib.metadata import PackageNotFoundError, version
    except ImportError:
        return ([{"id": tests[0].id, "status": "blocked", "duration_ms": 0,
                  "code": "PLAYWRIGHT_UNAVAILABLE", "steps": []}]
                + [{"id": test.id, "status": "skipped", "duration_ms": 0,
                    "code": "PREREQUISITE_BLOCKED", "steps": []} for test in tests[1:]])
    try:
        installed = tuple(int(part) for part in version("playwright").split(".")[:2])
    except (PackageNotFoundError, ValueError):
        installed = (0, 0)
    if installed < (1, 48):
        return ([{"id": tests[0].id, "status": "blocked", "duration_ms": 0,
                  "code": "PLAYWRIGHT_VERSION_UNSUPPORTED", "steps": []}]
                + [{"id": test.id, "status": "skipped", "duration_ms": 0,
                    "code": "PREREQUISITE_BLOCKED", "steps": []} for test in tests[1:]])
    results = []
    async with async_playwright() as playwright:
        for index, test in enumerate(tests):
            if any(row["status"] == "blocked" for row in results):
                result = {"id": test.id, "status": "skipped", "duration_ms": 0,
                          "code": "PREREQUISITE_BLOCKED", "steps": []}
            else:
                test_span = journal.start("run", test_id=test.id) if journal else None
                try:
                    result = await _run_test(playwright, profile, test, journal=journal)
                except asyncio.CancelledError:
                    if test_span:
                        test_span.finish("cancelled", error_code="CANCELLED")
                    raise
                if test_span:
                    status = result["status"]
                    test_span.finish(
                        "blocked" if status == "blocked" else status,
                        error_code=result.get("code"),
                    )
            results.append(result)
            if on_result:
                on_result(index, result)
    return results
