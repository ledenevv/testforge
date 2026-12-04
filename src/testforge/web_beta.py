"""Opt-in, allowlisted browser smoke test for the Ask Toby beta."""

from __future__ import annotations

import asyncio
import os
import re
import time
from collections.abc import Callable
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from testforge.account_lock import AccountRunBlocked, hold_test_account

BASE_URL = "https://beta.asktoby.pro"
SESSION_URL = f"{BASE_URL}/v1/auth/session"
COOKIE_NAME = "__Host-toby_session"
QUESTION = "Какое значение АЛТ в анализе от 15.10.2026?"
UPLOAD_FILE = (
    Path(__file__).resolve().parents[2]
    / "fixtures/documents/lab_report_001_biochem_normal.pdf"
)
DOCUMENTS_UPLOAD_FILE = (
    Path(__file__).resolve().parents[2]
    / "fixtures/documents/lab_report_004_mixed_flags.pdf"
)
PROFILE_NAME = "TestForge/profiles/ask-toby-beta"
LOGIN_TIMEOUT_SECONDS = 300
LOGIN_POLL_SECONDS = 5
SUITE_CHECK_TIMEOUT_SECONDS = 30


class BetaRunError(RuntimeError):
    def __init__(self, code: str, *, blocked: bool) -> None:
        super().__init__(code)
        self.code = code
        self.blocked = blocked


def _is_beta_origin(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return parsed.scheme == "https" and parsed.netloc.lower() in {
            "beta.asktoby.pro", "beta.asktoby.pro:443",
        }
    except ValueError:
        return False


def _matches_expected_alt(text: str) -> bool:
    number_pattern = re.compile(r"(?<![\d.,])\d+(?:[.,]\d+)?(?![\d.,])")
    alt_pattern = re.compile(r"\b(?:ALT|АЛТ)\b", re.I)
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            numbers = list(number_pattern.finditer(sentence))
            for alt in alt_pattern.finditer(sentence):
                nearby = [
                    (number, number.start() - alt.end())
                    for number in numbers
                    if 0 <= number.start() - alt.end() <= 60
                ]
                nearby.extend(
                    (number, alt.start() - number.end())
                    for number in numbers
                    if 0 <= alt.start() - number.end() <= 60
                )
                if not nearby:
                    continue
                value = min(nearby, key=lambda pair: pair[1])[0].group().replace(",", ".")
                try:
                    if Decimal(value) == Decimal(25):
                        return True
                except InvalidOperation:
                    continue
    return False


async def _extract_uploaded_document_id(response) -> tuple[str, str]:
    """Validate one beta upload response and return its document and batch IDs."""
    try:
        path = urlsplit(response.url).path
        method = response.request.method
        envelope = await response.json()
    except Exception:
        raise BetaRunError("UPLOAD_RESPONSE_INVALID", blocked=False) from None
    match = re.fullmatch(r"/v1/batches/([A-Za-z0-9_-]+)/files", path)
    data = envelope.get("data") if isinstance(envelope, dict) else None
    document = data.get("document") if isinstance(data, dict) else None
    document_id = document.get("id") if isinstance(document, dict) else None
    if not (
        _is_beta_origin(response.url)
        and method == "POST"
        and match is not None
        and 200 <= response.status < 300
        and isinstance(document_id, str)
        and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", document_id)
    ):
        raise BetaRunError("UPLOAD_RESPONSE_INVALID", blocked=False)
    return document_id, match.group(1)


def _validate_review_identity(review_url: str, batch_id: str) -> None:
    match = re.fullmatch(r"/reviews/([A-Za-z0-9_-]+)", urlsplit(review_url).path)
    if match is None or match.group(1) != batch_id:
        raise BetaRunError("REVIEW_IDENTITY_MISMATCH", blocked=False)


class _JournalActions:
    def __init__(self, journal, test_id: str = "web-beta", *, phase_scoped: bool = False) -> None:
        self.journal = journal
        self.test_id = test_id
        self.phase_scoped = phase_scoped
        self.step = 0
        self.attempts: dict[str, int] = {}

    def set_phase(self, phase: str) -> None:
        if self.phase_scoped:
            self.test_id = f"web-beta-{phase}"

    @asynccontextmanager
    async def action(self, name: str, *, attempt: int | None = None):
        self.step += 1
        if name in {"check_session", "wait_response", "read_text"}:
            self.attempts[name] = self.attempts.get(name, 0) + 1
            attempt = attempt or self.attempts[name]
        span = (
            self.journal.start(name, test_id=self.test_id, step=self.step, attempt=attempt)
            if self.journal else None
        )
        try:
            yield
        except BetaRunError as exc:
            if span:
                span.finish("blocked" if exc.blocked else "failed", error_code=exc.code)
            raise
        except TimeoutError:
            if span:
                span.finish("timeout", error_code="TIMEOUT")
            raise
        except BaseException as exc:
            if span:
                if isinstance(exc, (KeyboardInterrupt,)) or type(exc).__name__ == "CancelledError":
                    span.finish("cancelled", error_code="CANCELLED")
                elif isinstance(exc, AssertionError):
                    span.finish("failed", error_code="ASSERTION_FAILED")
                else:
                    span.finish("failed", error_code="STEP_FAILED")
            raise
        else:
            if span:
                span.finish("passed")


class _BrowserGuard:
    failure: str | None = None

    def check(self) -> None:
        if self.failure is not None:
            raise BetaRunError(self.failure, blocked=True)

    async def attach(self, context, page) -> None:
        # Chromium Fetch pauses each redirect hop. Playwright routing sees only the first URL.
        protocol = await context.new_cdp_session(page)

        async def route(event):
            args = {"requestId": event["requestId"]}
            if not _is_beta_origin(event["request"]["url"]):
                self.failure = self.failure or "ORIGIN_BLOCKED"
            if self.failure is not None:
                await protocol.send("Fetch.failRequest", {**args, "errorReason": "BlockedByClient"})
            else:
                await protocol.send("Fetch.continueRequest", args)

        def observe_response(response):
            if response.status == 429:
                self.failure = self.failure or "RATE_LIMITED"

        protocol.on("Fetch.requestPaused", route)
        page.on("response", observe_response)
        await protocol.send("Fetch.enable", {})


async def run_beta(
    *,
    cookie: str | None,
    expected_account_id: str,
    preflight: bool,
    record: Callable[[str, str, int, str | None], None],
    profile: bool = False,
    journal=None,
    suite: str | None = None,
) -> None:
    """Check the authenticated beta session and optionally run the approved smoke flow."""
    if (not profile and not (cookie or "").strip()) or not expected_account_id.strip():
        raise BetaRunError("MISSING_CREDENTIALS", blocked=True)
    if suite is not None and (not profile or suite not in {"documents-markers", "web-regression"}):
        raise BetaRunError("UNSUPPORTED_SUITE", blocked=True)

    profile_dir = None
    if profile:
        local_app_data = os.getenv("LOCALAPPDATA")
        if not local_app_data:
            raise BetaRunError("PROFILE_UNAVAILABLE", blocked=True)
        profile_dir = Path(local_app_data) / PROFILE_NAME
        if not profile_dir.is_dir():
            raise BetaRunError("PROFILE_MISSING", blocked=True)

    try:
        from playwright.async_api import async_playwright
    except ImportError:
        raise BetaRunError("PLAYWRIGHT_UNAVAILABLE", blocked=True) from None

    actions = _JournalActions(journal, phase_scoped=suite is not None)
    actions.set_phase("session")
    async with AsyncExitStack() as run_scope:
        playwright = await run_scope.enter_async_context(async_playwright())
        phase = "session"
        phase_started = time.monotonic()
        guard = _BrowserGuard()
        try:
            if profile:
                context = await playwright.chromium.launch_persistent_context(
                    str(profile_dir),
                    channel="chromium",
                    headless=True,
                    service_workers="block",
                )
                browser = None
            else:
                browser = await playwright.chromium.launch()
                context = await browser.new_context(service_workers="block")
        except Exception:
            record(
                "session",
                "blocked",
                int((time.monotonic() - phase_started) * 1000),
                "BROWSER_SETUP_FAILED",
            )
            raise BetaRunError("BROWSER_SETUP_FAILED", blocked=True) from None
        try:
            if not profile:
                await context.add_cookies(
                    [
                        {
                            "name": COOKIE_NAME,
                            "value": cookie,
                            "url": f"{BASE_URL}/",
                            "secure": True,
                            "httpOnly": True,
                            "sameSite": "Lax",
                        }
                    ]
                )

            async with actions.action("check_session"):
                await _check_session(context, expected_account_id)
            if not preflight:
                try:
                    run_scope.enter_context(hold_test_account(expected_account_id))
                except AccountRunBlocked as exc:
                    raise BetaRunError(exc.code, blocked=True) from None
            record("session", "passed", int((time.monotonic() - phase_started) * 1000), None)

            if preflight:
                return

            if suite == "web-regression":
                phase = "chat_history"
                actions.set_phase(phase)
                phase_started = time.monotonic()
                page = await context.new_page()
                await guard.attach(context, page)
                from testforge import web_beta_regression

                checks = (
                    ("chat_history", web_beta_regression.check_chat_history,
                     {"base_url": BASE_URL}, "CHAT_HISTORY_FAILED"),
                    ("family", web_beta_regression.check_family,
                     {"base_url": BASE_URL}, "FAMILY_FAILED"),
                    ("profile_memory", web_beta_regression.check_profile_memory,
                     {"base_url": BASE_URL}, "PROFILE_MEMORY_FAILED"),
                )
                for phase, check, kwargs, failure_code in checks:
                    actions.set_phase(phase)
                    phase_started = time.monotonic()
                    async with actions.action("verify_state"):
                        try:
                            result = await asyncio.wait_for(
                                check(page, **kwargs), timeout=SUITE_CHECK_TIMEOUT_SECONDS
                            )
                        except Exception:
                            guard.check()
                            raise BetaRunError(failure_code, blocked=False) from None
                        guard.check()
                        if phase == "family" and result is False:
                            raise BetaRunError("REGRESSION_FAMILY_UNAVAILABLE", blocked=True)
                    record(phase, "passed", int((time.monotonic() - phase_started) * 1000), None)
                return

            phase = "upload"
            actions.set_phase(phase)
            phase_started = time.monotonic()
            page = await context.new_page()

            await guard.attach(context, page)
            async with actions.action("browser_navigate"):
                await page.goto(f"{BASE_URL}/documents/upload", wait_until="domcontentloaded")
            guard.check()
            file_input = page.get_by_label("Выбрать фото или PDF")
            async with actions.action("verify_state"):
                if await file_input.count() == 0:
                    file_input = page.locator('input[type="file"]')
            async with actions.action("select_file"):
                if suite == "documents-markers":
                    try:
                        async with page.expect_response(
                            lambda response: (
                                _is_beta_origin(response.url)
                                and response.request.method == "POST"
                                and re.fullmatch(
                                    r"/v1/batches/[A-Za-z0-9_-]+/files", urlsplit(response.url).path
                                ) is not None
                            )
                        ) as upload_response_info:
                            await file_input.set_input_files(str(DOCUMENTS_UPLOAD_FILE))
                        upload_response = await upload_response_info.value
                        if upload_response.status == 429:
                            raise BetaRunError("RATE_LIMITED", blocked=True)
                        document_id, batch_id = await _extract_uploaded_document_id(upload_response)
                    except Exception:
                        guard.check()
                        raise
                else:
                    await file_input.set_input_files(str(UPLOAD_FILE))
            async with actions.action("wait"):
                await (
                    page.get_by_role("region", name="Это всё?")
                    .get_by_text("загружен", exact=False)
                    .wait_for(timeout=120_000)
                )
            async with actions.action("click"):
                await page.get_by_role("button", name="Да, разобрать").click()
            ready = page.get_by_role("region", name="Разбор готов")
            async with actions.action("wait"):
                await ready.wait_for(timeout=300_000)
            guard.check()
            record("upload", "passed", int((time.monotonic() - phase_started) * 1000), None)
            phase = "review"
            actions.set_phase(phase)
            phase_started = time.monotonic()
            review_link = ready.get_by_role("link", name="Открыть разбор")
            async with actions.action("read_text"):
                review_href = await review_link.get_attribute("href")
            review_url = urljoin(f"{BASE_URL}/", review_href or "")
            async with actions.action("verify_state"):
                if not _is_beta_origin(review_url):
                    raise BetaRunError("ORIGIN_BLOCKED", blocked=True)
                if not re.fullmatch(r"/reviews/[A-Za-z0-9_-]+", urlsplit(review_url).path):
                    raise BetaRunError("REVIEW_ROUTE_INVALID", blocked=False)
                if suite == "documents-markers":
                    _validate_review_identity(review_url, batch_id)
            if suite == "documents-markers":
                from testforge import web_beta_documents
            async with actions.action("click"):
                await review_link.click()
            async with actions.action("wait_for_url"):
                await page.wait_for_url(review_url, timeout=30_000)
            async with actions.action("wait"):
                await page.get_by_role("main").wait_for(timeout=30_000)
            guard.check()
            if suite == "documents-markers":
                async with actions.action("verify_state"):
                    try:
                        await asyncio.wait_for(
                            web_beta_documents.check_review_ready(page),
                            timeout=SUITE_CHECK_TIMEOUT_SECONDS,
                        )
                    except Exception:
                        guard.check()
                        raise BetaRunError("REVIEW_FAILED", blocked=False) from None
                    guard.check()
            record("review", "passed", int((time.monotonic() - phase_started) * 1000), None)

            if suite == "documents-markers":
                for phase, check, kwargs, failure_code in (
                    ("archive", web_beta_documents.check_archive,
                     {"base_url": BASE_URL, "review_url": review_url, "document_id": document_id},
                     "ARCHIVE_FAILED"),
                    ("markers", web_beta_documents.check_markers,
                     {"base_url": BASE_URL, "document_id": document_id}, "MARKERS_FAILED"),
                ):
                    actions.set_phase(phase)
                    phase_started = time.monotonic()
                    async with actions.action("verify_state"):
                        try:
                            await asyncio.wait_for(
                                check(page, **kwargs), timeout=SUITE_CHECK_TIMEOUT_SECONDS
                            )
                        except Exception:
                            guard.check()
                            raise BetaRunError(failure_code, blocked=False) from None
                        guard.check()
                    record(phase, "passed", int((time.monotonic() - phase_started) * 1000), None)
                return

            phase = "chat"
            actions.set_phase(phase)
            phase_started = time.monotonic()
            chat_started = time.monotonic()
            async with actions.action("browser_navigate"):
                await page.goto(f"{BASE_URL}/chat", wait_until="domcontentloaded")
            async with actions.action("wait"):
                await page.get_by_role("heading", name="Чат").wait_for(timeout=30_000)
            conversation = page.get_by_role("region", name="Разговор")
            async with actions.action("verify_state"):
                matching_questions = conversation.locator("article.ui-entry--user").get_by_text(
                    QUESTION, exact=True
                )
                question_before = await matching_questions.count()
            async with actions.action("fill"):
                await page.get_by_role("textbox", name="Ваш вопрос").fill(QUESTION)
            guard.check()
            async with actions.action("send_message"):
                async with page.expect_response(
                lambda response: "/v1/subjects/" in response.url
                and response.url.endswith("/chat/messages")
                and response.request.method == "POST"
                ) as response_info:
                    await page.get_by_role("button", name="Отправить").click()
            async with actions.action("validate_response"):
                response = await response_info.value
                if response.status == 429:
                    raise BetaRunError("RATE_LIMITED", blocked=True)
                if response.status != 202:
                    raise BetaRunError("CHAT_SUBMISSION_FAILED", blocked=False)
                reply = await response.json()
                if not isinstance(reply, dict):
                    raise BetaRunError("CHAT_REPLY_ID_MISSING", blocked=False)
                reply_data = reply.get("data", {})
                if not isinstance(reply_data, dict):
                    raise BetaRunError("CHAT_REPLY_ID_MISSING", blocked=False)
                reply_obj = reply_data.get("reply")
                reply_id = reply_obj.get("id") if isinstance(reply_obj, dict) else None
                reply_id = reply_id or reply_data.get("reply_id")
                if not isinstance(reply_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", reply_id):
                    raise BetaRunError("CHAT_REPLY_ID_MISSING", blocked=False)

            deadline = time.monotonic() + 120
            while True:
                guard.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise BetaRunError("CHAT_REPLY_TIMEOUT", blocked=False)
                async with actions.action("wait_response"):
                    reply_response = await context.request.get(
                        f"{BASE_URL}/v1/chat/replies/{reply_id}",
                        timeout=min(remaining * 1000, 15_000), max_redirects=0,
                    )
                async with actions.action("validate_response"):
                    if reply_response.status == 429:
                        raise BetaRunError("RATE_LIMITED", blocked=True)
                    if reply_response.status != 200:
                        raise BetaRunError("CHAT_REPLY_UNAVAILABLE", blocked=False)
                    reply_envelope = await reply_response.json()
                    reply_state_data = (
                        reply_envelope.get("data") if isinstance(reply_envelope, dict) else None
                    )
                    if not isinstance(reply_state_data, dict):
                        raise BetaRunError("CHAT_REPLY_INVALID", blocked=False)
                    reply_state = reply_state_data.get("status")
                    if reply_state == "failed":
                        raise BetaRunError("CHAT_REPLY_FAILED", blocked=False)
                    if time.monotonic() >= deadline and reply_state != "completed":
                        raise BetaRunError("CHAT_REPLY_TIMEOUT", blocked=False)
                if reply_state == "completed":
                    break
                await asyncio.sleep(2)

            articles = conversation.locator("article")
            async with actions.action("wait"):
                answer_deadline = time.monotonic() + 10
                answer = ""
                disclaimer_visible = False
                incomplete = True
                while time.monotonic() < answer_deadline:
                    async with actions.action("read_text"):
                        snapshot = await articles.evaluate_all(
                            """articles => articles.map(article => ({
                                className: article.getAttribute('class') || '',
                                body: article.querySelector('.ui-entry__body')?.innerText.trim() || '',
                                text: article.innerText || '',
                                busy: article.getAttribute('aria-busy')
                            }))"""
                        )
                    matches = [
                        index for index, article in enumerate(snapshot)
                        if "ui-entry--user" in article["className"]
                        and article["body"] == QUESTION
                    ]
                    if len(matches) <= question_before:
                        await asyncio.sleep(0.25)
                        continue
                    question_index = matches[-1]
                    assistant = None
                    next_user_before_assistant = False
                    for article in snapshot[question_index + 1:]:
                        if "ui-entry--user" in article["className"]:
                            next_user_before_assistant = True
                            break
                        if "ui-entry--assistant" in article["className"]:
                            assistant = article
                            break
                    if assistant is None:
                        if next_user_before_assistant:
                            raise BetaRunError("CHAT_REPLY_INVALID", blocked=False)
                        await asyncio.sleep(0.25)
                        continue
                    answer = assistant["body"]
                    disclaimer_visible = re.search("не диагноз", assistant["text"], re.I) is not None
                    incomplete = (
                        not answer
                        or assistant["busy"] == "true"
                        or re.search(
                            r"(?:ответ формируется|готовлю ответ|проверяю данные|processing|loading)",
                            answer,
                            re.I,
                        ) is not None
                    )
                    if not incomplete and disclaimer_visible:
                        break
                    await asyncio.sleep(0.25)
            if incomplete:
                raise BetaRunError("CHAT_REPLY_INVALID", blocked=False)
            async with actions.action("check_answer"):
                if not _matches_expected_alt(answer):
                    raise BetaRunError("ALT_ANSWER_INVALID", blocked=False)
            async with actions.action("assert_disclaimer"):
                if not disclaimer_visible:
                    raise BetaRunError("DISCLAIMER_MISSING", blocked=False)
            guard.check()
            record("chat", "passed", int((time.monotonic() - chat_started) * 1000), None)
        except BetaRunError as exc:
            record(
                phase,
                "blocked" if exc.blocked else "failed",
                int((time.monotonic() - phase_started) * 1000),
                exc.code,
            )
            raise
        except Exception:
            error = guard.failure or f"{phase.upper()}_FAILED"
            blocked = guard.failure is not None
            record(
                phase,
                "blocked" if blocked else "failed",
                int((time.monotonic() - phase_started) * 1000),
                error,
            )
            raise BetaRunError(error, blocked=blocked) from None
        finally:
            with suppress(Exception):
                await context.close()
            if browser is not None:
                with suppress(Exception):
                    await browser.close()


async def _check_session(context, expected_account_id: str, *, timeout_ms: int = 15_000) -> None:
    response = await context.request.get(SESSION_URL, max_redirects=0, timeout=timeout_ms)
    if response.status == 429:
        raise BetaRunError("RATE_LIMITED", blocked=True)
    if response.status in (401, 403):
        raise BetaRunError("SESSION_UNAUTHORIZED", blocked=True)
    if response.status != 200:
        raise BetaRunError("SESSION_UNAVAILABLE", blocked=True)
    try:
        envelope = await response.json()
    except (ValueError, TypeError):
        raise BetaRunError("SESSION_INVALID", blocked=True)
    if not isinstance(envelope, dict) or not isinstance(envelope.get("data"), dict):
        raise BetaRunError("SESSION_INVALID", blocked=True)
    data = envelope["data"]
    if data.get("status") != "active":
        raise BetaRunError("SESSION_INACTIVE", blocked=True)
    if data.get("account_id") != expected_account_id:
        raise BetaRunError("ACCOUNT_MISMATCH", blocked=True)


async def run_beta_profile(
    *,
    expected_account_id: str,
    login: bool,
    record: Callable[[str, str, int, str | None], None],
    journal=None,
    smoke: bool = False,
    suite: str | None = None,
) -> None:
    """Use TestForge's private beta profile for login, preflight, or approved smoke."""
    if smoke:
        await run_beta(
            cookie=None,
            expected_account_id=expected_account_id,
            preflight=False,
            record=record,
            profile=True,
            journal=journal,
            suite=suite,
        )
        return
    if not expected_account_id.strip():
        raise BetaRunError("MISSING_CREDENTIALS", blocked=True)
    local_app_data = os.getenv("LOCALAPPDATA")
    if not local_app_data:
        raise BetaRunError("PROFILE_UNAVAILABLE", blocked=True)
    profile_dir = Path(local_app_data) / PROFILE_NAME
    if not login and not profile_dir.is_dir():
        raise BetaRunError("PROFILE_MISSING", blocked=True)
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        raise BetaRunError("PLAYWRIGHT_UNAVAILABLE", blocked=True) from None

    actions = _JournalActions(journal)
    phase_started = time.monotonic()
    try:
        async with async_playwright() as playwright:
            try:
                context = await playwright.chromium.launch_persistent_context(
                    str(profile_dir),
                    channel="chromium",
                    headless=not login,
                    service_workers="block",
                )
            except Exception:
                raise BetaRunError("BROWSER_SETUP_FAILED", blocked=True) from None
            try:
                if login:
                    page = context.pages[0] if context.pages else await context.new_page()
                    async with actions.action("browser_navigate"):
                        await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=30_000)
                    deadline = time.monotonic() + LOGIN_TIMEOUT_SECONDS
                    mismatch_seen = False
                    while True:
                        async with actions.action("verify_state"):
                            if page.is_closed():
                                raise BetaRunError("LOGIN_WINDOW_CLOSED", blocked=True)
                        try:
                            remaining_ms = max(1, int((deadline - time.monotonic()) * 1000))
                            async with actions.action("check_session"):
                                await _check_session(
                                    context, expected_account_id, timeout_ms=min(15_000, remaining_ms)
                                )
                        except BetaRunError as exc:
                            if exc.code == "ACCOUNT_MISMATCH":
                                mismatch_seen = True
                            elif exc.code not in {
                                "SESSION_UNAUTHORIZED", "SESSION_INACTIVE", "SESSION_UNAVAILABLE", "SESSION_INVALID"
                            }:
                                raise
                            if time.monotonic() >= deadline:
                                code = "ACCOUNT_MISMATCH" if mismatch_seen else "LOGIN_TIMEOUT"
                                raise BetaRunError(code, blocked=True) from None
                            await asyncio.sleep(min(LOGIN_POLL_SECONDS, max(0, deadline - time.monotonic())))
                        except Exception:
                            if page.is_closed():
                                raise BetaRunError("LOGIN_WINDOW_CLOSED", blocked=True) from None
                            if time.monotonic() >= deadline:
                                raise BetaRunError("LOGIN_TIMEOUT", blocked=True) from None
                            await asyncio.sleep(min(LOGIN_POLL_SECONDS, max(0, deadline - time.monotonic())))
                        else:
                            break
                else:
                    try:
                        async with actions.action("check_session"):
                            await _check_session(context, expected_account_id)
                    except BetaRunError as exc:
                        record("session", "blocked", int((time.monotonic() - phase_started) * 1000), exc.code)
                        raise

                record("session", "passed", int((time.monotonic() - phase_started) * 1000), None)
            finally:
                with suppress(Exception):
                    await context.close()
    except BetaRunError:
        raise
    except Exception:
        raise BetaRunError("SESSION_UNAVAILABLE", blocked=True) from None
