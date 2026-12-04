from __future__ import annotations

import sys
import json
import asyncio
from types import ModuleType
from typing import Any

import pytest

from testforge.reporting.agent_actions import AgentActionJournal
from testforge.web_beta import (
    BetaRunError,
    _BrowserGuard,
    _matches_expected_alt,
    _extract_uploaded_document_id,
    run_beta,
    run_beta_profile,
)


@pytest.mark.parametrize("document_id", ["doc-42", "opaque_ID-7"])
def test_documents_upload_response_extracts_opaque_id(document_id):
    response = _SmokeResponse(
        {"data": {"document": {"id": document_id}}},
        201,
        url="https://beta.asktoby.pro/v1/batches/batch-1/files",
    )

    assert _run_without_event_loop(_extract_uploaded_document_id(response)) == (document_id, "batch-1")


@pytest.mark.parametrize(
    ("payload", "status", "url"),
    [
        ({"data": {"document": {"id": "bad/id"}}}, 201, "https://beta.asktoby.pro/v1/batches/batch-1/files"),
        ({"data": {"document": {"id": "doc-1"}}}, 500, "https://beta.asktoby.pro/v1/batches/batch-1/files"),
        ({"data": None}, 201, "https://beta.asktoby.pro/v1/batches/batch-1/files"),
        ({"data": []}, 201, "https://beta.asktoby.pro/v1/batches/batch-1/files"),
        ({"data": {"document": {"id": "doc-1"}}}, 201, "https://beta.asktoby.pro/v1/batches/batch-1/other"),
    ],
)
def test_documents_upload_response_rejects_bad_response_contract(payload, status, url):
    response = _SmokeResponse(payload, status, url=url)
    with pytest.raises(BetaRunError) as error:
        _run_without_event_loop(_extract_uploaded_document_id(response))

    assert error.value.code == "UPLOAD_RESPONSE_INVALID"
    assert error.value.blocked is False


def test_documents_review_must_match_uploaded_batch():
    from testforge.web_beta import _validate_review_identity

    with pytest.raises(BetaRunError) as error:
        _validate_review_identity("https://beta.asktoby.pro/reviews/old-review", "new-batch")

    assert error.value.code == "REVIEW_IDENTITY_MISMATCH"
    assert error.value.blocked is False


class _Response:
    def __init__(self, payload: dict[str, Any], status: int = 200) -> None:
        self.status = status
        self._payload = payload

    async def json(self) -> dict[str, Any]:
        return self._payload


class _Request:
    def __init__(self, response: _Response) -> None:
        self.response = response
        self.calls: list[str] = []

    async def get(self, url: str, **_: Any) -> _Response:
        self.calls.append(url)
        return self.response


class _Context:
    def __init__(self, request: _Request) -> None:
        self.request = request
        self.cookies: list[dict[str, Any]] = []
        self.page_created = False
        self.pages: list[_Page] = []
        self.closed = False
        self.protocol = _CDPSession()

    async def add_cookies(self, cookies: list[dict[str, Any]]) -> None:
        self.cookies.extend(cookies)

    async def new_cdp_session(self, page: Any) -> _CDPSession:
        return self.protocol

    async def new_page(self) -> _Page:
        self.page_created = True
        page = _Page()
        self.pages.append(page)
        return page

    async def close(self) -> None:
        self.closed = True


class _Browser:
    def __init__(self, context: _Context) -> None:
        self.context = context
        self.closed = False

    async def new_context(self, **_: Any) -> _Context:
        return self.context

    async def close(self) -> None:
        self.closed = True


class _Chromium:
    def __init__(self, browser: _Browser) -> None:
        self.browser = browser

    async def launch(self) -> _Browser:
        return self.browser

    async def launch_persistent_context(self, user_data_dir: str, **options: Any) -> _Context:
        self.user_data_dir = user_data_dir
        self.persistent_options = options
        return self.browser.context


class _Playwright:
    def __init__(self, chromium: _Chromium) -> None:
        self.chromium = chromium

    async def __aenter__(self) -> _Playwright:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None


class _CDPSession:
    def __init__(self) -> None:
        self.listeners: dict[str, Any] = {}
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def on(self, name: str, handler: Any) -> None:
        self.listeners[name] = handler

    async def send(self, name: str, params: dict[str, Any]) -> None:
        self.sent.append((name, params))


class _Page:
    def __init__(self) -> None:
        self.listeners: dict[str, Any] = {}
        self.visited: list[str] = []
        self.closed = False

    def on(self, name: str, handler: Any) -> None:
        self.listeners[name] = handler

    async def goto(self, url: str, **_: Any) -> None:
        self.visited.append(url)

    def is_closed(self) -> bool:
        return self.closed


class _SmokeResponse(_Response):
    def __init__(self, payload: dict[str, Any], status: int = 200, *, url: str = "") -> None:
        super().__init__(payload, status)
        self.url = url
        self.request = type("RequestInfo", (), {"method": "POST"})()


class _SmokeRequest(_Request):
    async def get(self, url: str, **kwargs: Any) -> _Response:
        self.calls.append(url)
        if url.endswith("/v1/auth/session"):
            return self.response
        if "/v1/chat/replies/" in url:
            return _Response({"data": {"status": "completed"}})
        raise AssertionError(f"unexpected request: {url}")


class _ResponseWait:
    def __init__(self, response: _SmokeResponse) -> None:
        self._response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    @property
    def value(self):
        async def resolved():
            return self._response

        return resolved()


class _SmokeLocator:
    def __init__(self, page: _SmokePage, kind: str, index: int | None = None) -> None:
        self.page = page
        self.kind = kind
        self.index = index

    @property
    def last(self):
        return _SmokeLocator(self.page, self.kind, max(0, self.page.user_questions.__len__() - 1))

    @property
    def first(self):
        index = self.index if self.kind in {"article_disclaimer", "disclaimer"} else 0
        return _SmokeLocator(self.page, self.kind, index)

    def get_by_role(self, role: str, *, name: str | None = None):
        if role == "link" and name == "Открыть разбор":
            return _SmokeLocator(self.page, "review_link")
        return _SmokeLocator(self.page, f"role:{role}:{name}")

    def get_by_text(self, text: Any, *, exact: bool = False):
        if self.kind == "user_list" and text == QUESTION and exact:
            return _SmokeLocator(self.page, "matching_questions")
        if self.kind == "article_item" and text == QUESTION and exact:
            return _SmokeLocator(self.page, "article_question", self.index)
        if self.kind == "assistant_item":
            return _SmokeLocator(self.page, "disclaimer", self.index)
        if self.kind == "article_item":
            return _SmokeLocator(self.page, "article_disclaimer", self.index)
        return _SmokeLocator(self.page, "text")

    def locator(self, selector: str):
        if selector == "article.ui-entry--assistant":
            return _SmokeLocator(self.page, "assistant_list")
        if selector == "article.ui-entry--user":
            return _SmokeLocator(self.page, "user_list")
        if selector == "article":
            return _SmokeLocator(self.page, "articles")
        if selector == ".ui-entry__body":
            kind = "article_answer_body" if self.kind == "article_item" else "answer_body"
            return _SmokeLocator(self.page, kind, self.index)
        return _SmokeLocator(self.page, selector)

    async def count(self) -> int:
        if self.kind == "assistant_list":
            return len(self.page.assistant_answers)
        if self.kind == "articles":
            return len(self.page.article_order)
        if self.kind == "matching_questions":
            return sum(question == QUESTION for question in self.page.user_questions)
        if self.kind == "article_question":
            article = self.page.article_order[self.index]
            return int(article["kind"] == "user" and article.get("question") == QUESTION)
        if self.kind == "file_input":
            return 1
        return 1

    async def evaluate_all(self, _expression: str):
        assert self.kind == "articles"
        return [
            {
                "className": f"ui-entry--{article['kind']}",
                "body": article.get("question", article.get("answer", "")),
                "text": article.get("question", article.get("answer", "")),
                "busy": "false",
            }
            for article in self.page.article_order
        ]

    def nth(self, index: int):
        if self.kind == "articles":
            return _SmokeLocator(self.page, "article_item", index)
        if self.kind == "matching_questions":
            return _SmokeLocator(self.page, "matching_question_item", index)
        return _SmokeLocator(self.page, "assistant_item", index)

    async def wait_for(self, **_: Any) -> None:
        return None

    async def set_input_files(self, path: str) -> None:
        self.page.selected_file = path

    async def fill(self, value: str) -> None:
        self.page.question = value

    async def click(self) -> None:
        if self.kind == "review_link":
            self.page.url = "https://beta.asktoby.pro/reviews/review-1"
            self.page.visited.append(self.page.url)
        elif self.kind == "role:button:Отправить":
            self.page.user_questions.append(QUESTION)
            self.page.article_order.append({"kind": "user", "question": QUESTION})
            if self.page.intervening_user:
                self.page.article_order.append({"kind": "user", "question": "Другое сообщение"})
                self.page.article_order.append({
                    "kind": "assistant", "answer": "АЛТ 25 Ед/л. Это информационный разбор, не диагноз."
                })
            self.page.article_order.append({"kind": "assistant", "answer": self.page.new_answer})

    async def get_attribute(self, name: str):
        if self.kind == "article_item" and name == "class":
            entry = self.page.article_order[self.index]
            return f"ui-entry--{entry['kind']}"
        if self.kind == "review_link" and name == "href":
            return "/reviews/review-1"
        if name == "aria-busy":
            return "false"
        return None

    async def inner_text(self) -> str:
        if self.kind == "article_answer_body":
            entry = self.page.article_order[self.index]
            return entry.get("answer", "")
        if self.kind == "answer_body":
            return self.page.assistant_answers[self.index]
        return ""

    async def is_visible(self) -> bool:
        if self.kind in {"disclaimer", "article_disclaimer"}:
            if self.kind == "article_disclaimer":
                answer = self.page.article_order[self.index].get("answer", "")
                return "не диагноз" in answer.lower()
            return "не диагноз" in self.page.assistant_answers[self.index].lower()
        return True


class _SmokePage(_Page):
    def __init__(self, *, new_answer: str, intervening_user: bool = False) -> None:
        super().__init__()
        self.url = "https://beta.asktoby.pro"
        self.user_questions = [QUESTION]
        self.intervening_user = intervening_user
        self.article_order = [
            {"kind": "user", "question": QUESTION},
            {"kind": "assistant", "answer": "АЛТ 25 Ед/л. Это информационный разбор, не диагноз."},
        ]
        self.new_answer = new_answer
        self.selected_file: str | None = None
        self.question = ""

    @property
    def assistant_answers(self):
        return [entry["answer"] for entry in self.article_order if entry["kind"] == "assistant"]

    def get_by_label(self, _label: str):
        return _SmokeLocator(self, "file_input")

    def get_by_role(self, role: str, *, name: str | None = None):
        if role == "region" and name == "Разговор":
            return _SmokeLocator(self, "conversation")
        if role == "button" and name == "Отправить":
            return _SmokeLocator(self, "role:button:Отправить")
        return _SmokeLocator(self, f"role:{role}:{name}")

    def locator(self, selector: str):
        if selector == 'input[type="file"]':
            return _SmokeLocator(self, "file_input")
        return _SmokeLocator(self, selector)

    async def goto(self, url: str, **_: Any) -> None:
        self.visited.append(url)
        self.url = url

    async def wait_for_url(self, url: str, **_: Any) -> None:
        assert self.url == url

    def expect_response(self, predicate):
        assert predicate(_SmokeResponse({}, url="https://beta.asktoby.pro/v1/subjects/subj-1/chat/messages"))
        return _ResponseWait(
            _SmokeResponse({"data": {"reply": {"id": "reply-1"}}}, 202,
                           url="https://beta.asktoby.pro/v1/subjects/subj-1/chat/messages")
        )


class _DocumentsPage(_SmokePage):
    def expect_response(self, predicate):
        response = _SmokeResponse(
            {"data": {"document": {"id": "doc-42"}}}, 201,
            url="https://beta.asktoby.pro/v1/batches/review-1/files",
        )
        assert predicate(response)
        return _ResponseWait(response)


QUESTION = "Какое значение АЛТ в анализе от 15.10.2026?"


def _install_playwright(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any], status: int = 200
):
    request = _Request(_Response(payload, status))
    context = _Context(request)
    browser = _Browser(context)
    playwright = _Playwright(_Chromium(browser))
    module = ModuleType("playwright.async_api")
    module.async_playwright = lambda: playwright
    package = ModuleType("playwright")
    package.async_api = module
    monkeypatch.setitem(sys.modules, "playwright", package)
    monkeypatch.setitem(sys.modules, "playwright.async_api", module)
    return request, context, browser


def _install_profile_smoke(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    session_status: int = 200,
    new_answer: str = "АЛТ 25 Ед/л. Это информационный разбор, не диагноз.",
    intervening_user: bool = False,
):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    profile_dir = tmp_path / "TestForge" / "profiles" / "ask-toby-beta"
    profile_dir.mkdir(parents=True)
    request, context, browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "acct-7"}}, session_status
    )
    context.request = _SmokeRequest(request.response)
    page = _SmokePage(new_answer=new_answer, intervening_user=intervening_user)

    async def new_page():
        context.page_created = True
        context.pages.append(page)
        return page

    context.new_page = new_page
    return context, browser, page


def test_documents_suite_wires_upload_identity_to_archive_and_markers(tmp_path, monkeypatch):
    from testforge import web_beta
    from testforge import web_beta_documents

    context, browser, _ = _install_profile_smoke(tmp_path, monkeypatch)
    page = _DocumentsPage(new_answer="unused")
    context.new_page = lambda: _async_page(page)
    monkeypatch.setattr(web_beta._BrowserGuard, "attach", lambda *_: _async_noop())
    calls = []
    async def check_archive(actual_page, *, base_url, review_url, document_id):
        calls.append(("archive", actual_page, base_url, review_url, document_id))

    async def check_markers(actual_page, *, base_url, document_id):
        calls.append(("markers", actual_page, base_url, document_id))

    async def check_review_ready(actual_page):
        calls.append(("review_ready", actual_page))

    monkeypatch.setattr(web_beta_documents, "check_archive", check_archive)
    monkeypatch.setattr(web_beta_documents, "check_markers", check_markers)
    monkeypatch.setattr(web_beta_documents, "check_review_ready", check_review_ready)
    async def no_loop_wait_for(awaitable, timeout):
        return await awaitable
    monkeypatch.setattr(web_beta.asyncio, "wait_for", no_loop_wait_for)
    records = []
    run_dir = tmp_path / "run-documents"
    run_dir.mkdir()
    journal = AgentActionJournal(run_dir, "web")

    _run_without_event_loop(run_beta(
        cookie=None, expected_account_id="acct-7", preflight=False,
        record=lambda *row: records.append(row), profile=True, suite="documents-markers",
        journal=journal,
    ))

    assert [row[0] for row in records] == ["session", "upload", "review", "archive", "markers"]
    assert page.selected_file.endswith("lab_report_004_mixed_flags.pdf")
    assert calls == [
        ("review_ready", page),
        ("archive", page, "https://beta.asktoby.pro", "https://beta.asktoby.pro/reviews/review-1", "doc-42"),
        ("markers", page, "https://beta.asktoby.pro", "doc-42"),
    ]
    terminal_rows = [json.loads(line) for line in journal.path.read_text().splitlines()[1::2]]
    assert {row["test_id"] for row in terminal_rows} == {
        "web-beta-session", "web-beta-upload", "web-beta-review",
        "web-beta-archive", "web-beta-markers",
    }


def test_documents_suite_rejects_stale_review_before_clicking(tmp_path, monkeypatch):
    from testforge import web_beta

    context, browser, _ = _install_profile_smoke(tmp_path, monkeypatch)
    page = _DocumentsPage(new_answer="unused")
    context.new_page = lambda: _async_page(page)
    monkeypatch.setattr(web_beta._BrowserGuard, "attach", lambda *_: _async_noop())
    monkeypatch.setattr(web_beta.asyncio, "wait_for", lambda awaitable, timeout: awaitable)
    original_get_attribute = _SmokeLocator.get_attribute

    async def stale_review_href(locator, name):
        if locator.kind == "review_link" and name == "href":
            return "/reviews/old-batch"
        return await original_get_attribute(locator, name)

    monkeypatch.setattr(_SmokeLocator, "get_attribute", stale_review_href)
    records = []
    run_dir = tmp_path / "run-stale"
    run_dir.mkdir()
    journal = AgentActionJournal(run_dir, "web")

    with pytest.raises(BetaRunError) as error:
        _run_without_event_loop(run_beta(
            cookie=None, expected_account_id="acct-7", preflight=False,
            record=lambda *row: records.append(row), profile=True,
            suite="documents-markers", journal=journal,
        ))

    assert error.value.code == "REVIEW_IDENTITY_MISMATCH"
    assert [row[:2] for row in records] == [
        ("session", "passed"), ("upload", "passed"), ("review", "failed")
    ]
    assert page.visited == ["https://beta.asktoby.pro/documents/upload"]
    journal_rows = [json.loads(line) for line in journal.path.read_text().splitlines()]
    assert any(
        row["status"] == "failed" and row.get("error_code") == "REVIEW_IDENTITY_MISMATCH"
        for row in journal_rows
    )
    assert any(
        row["test_id"] == "web-beta-review" and row.get("error_code") == "REVIEW_IDENTITY_MISMATCH"
        for row in journal_rows
    )


def test_documents_suite_review_readiness_failure_is_journaled(tmp_path, monkeypatch):
    from testforge import web_beta
    from testforge import web_beta_documents

    context, browser, _ = _install_profile_smoke(tmp_path, monkeypatch)
    page = _DocumentsPage(new_answer="unused")
    context.new_page = lambda: _async_page(page)
    monkeypatch.setattr(web_beta._BrowserGuard, "attach", lambda *_: _async_noop())
    monkeypatch.setattr(web_beta.asyncio, "wait_for", lambda awaitable, timeout: awaitable)
    async def check_review_ready(_page):
        raise ValueError("review content incomplete")

    monkeypatch.setattr(web_beta_documents, "check_review_ready", check_review_ready)
    run_dir = tmp_path / "run-not-ready"
    run_dir.mkdir()
    journal = AgentActionJournal(run_dir, "web")
    records = []

    with pytest.raises(BetaRunError) as error:
        _run_without_event_loop(run_beta(
            cookie=None, expected_account_id="acct-7", preflight=False,
            record=lambda *row: records.append(row), profile=True,
            suite="documents-markers", journal=journal,
        ))

    assert error.value.code == "REVIEW_FAILED"
    assert [row[:2] for row in records] == [
        ("session", "passed"), ("upload", "passed"), ("review", "failed")
    ]
    journal_rows = [json.loads(line) for line in journal.path.read_text().splitlines()]
    assert any(row["status"] == "failed" and row.get("error_code") == "REVIEW_FAILED"
               for row in journal_rows)


async def _async_page(page):
    return page


def test_web_regression_suite_runs_checks_without_writing(tmp_path, monkeypatch):
    from testforge import web_beta
    import testforge

    context, browser, page = _install_profile_smoke(tmp_path, monkeypatch)
    monkeypatch.setattr(web_beta._BrowserGuard, "attach", lambda *_: _async_noop())
    async def no_loop_wait_for(awaitable, timeout):
        return await awaitable
    monkeypatch.setattr(web_beta.asyncio, "wait_for", no_loop_wait_for)
    calls = []
    regression_module = ModuleType("testforge.web_beta_regression")

    async def check(name, actual_page, *, base_url):
        calls.append((name, actual_page, base_url))
        return True

    regression_module.check_chat_history = lambda page, **kwargs: check("chat_history", page, **kwargs)
    regression_module.check_family = lambda page, **kwargs: check("family", page, **kwargs)
    regression_module.check_profile_memory = lambda page, **kwargs: check("profile_memory", page, **kwargs)
    monkeypatch.setitem(sys.modules, "testforge.web_beta_regression", regression_module)
    monkeypatch.setattr(testforge, "web_beta_regression", regression_module, raising=False)
    records = []
    run_dir = tmp_path / "run-regression"
    run_dir.mkdir()
    journal = AgentActionJournal(run_dir, "web")

    _run_without_event_loop(run_beta(
        cookie=None, expected_account_id="acct-7", preflight=False,
        record=lambda *row: records.append(row), profile=True, suite="web-regression",
        journal=journal,
    ))

    assert [row[0] for row in records] == ["session", "chat_history", "family", "profile_memory"]
    assert [row[0] for row in calls] == ["chat_history", "family", "profile_memory"]
    assert all(call[1] is page and call[2] == "https://beta.asktoby.pro" for call in calls)
    assert page.visited == []
    terminal_rows = [json.loads(line) for line in journal.path.read_text().splitlines()[1::2]]
    assert {row["test_id"] for row in terminal_rows} == {
        "web-beta-session", "web-beta-chat_history", "web-beta-family",
        "web-beta-profile_memory",
    }


def test_web_regression_family_unavailable_records_one_blocked_phase(tmp_path, monkeypatch):
    from testforge import web_beta
    import testforge

    context, browser, page = _install_profile_smoke(tmp_path, monkeypatch)
    monkeypatch.setattr(web_beta._BrowserGuard, "attach", lambda *_: _async_noop())
    monkeypatch.setattr(web_beta.asyncio, "wait_for", lambda awaitable, timeout: awaitable)
    regression_module = ModuleType("testforge.web_beta_regression")

    async def passed(_page, *, base_url):
        return True

    async def family_missing(_page, *, base_url):
        return False

    regression_module.check_chat_history = passed
    regression_module.check_family = family_missing
    regression_module.check_profile_memory = passed
    monkeypatch.setitem(sys.modules, "testforge.web_beta_regression", regression_module)
    monkeypatch.setattr(testforge, "web_beta_regression", regression_module, raising=False)
    records = []
    run_dir = tmp_path / "run-family-blocked"
    run_dir.mkdir()
    journal = AgentActionJournal(run_dir, "web")

    with pytest.raises(BetaRunError) as error:
        _run_without_event_loop(run_beta(
            cookie=None, expected_account_id="acct-7", preflight=False,
            record=lambda *row: records.append(row), profile=True,
            suite="web-regression", journal=journal,
        ))

    assert error.value.code == "REGRESSION_FAMILY_UNAVAILABLE"
    assert error.value.blocked is True
    assert [row[:2] for row in records] == [
        ("session", "passed"), ("chat_history", "passed"), ("family", "blocked")
    ]
    terminal_rows = [json.loads(line) for line in journal.path.read_text().splitlines()[1::2]]
    assert [row["test_id"] for row in terminal_rows] == [
        "web-beta-session", "web-beta-chat_history", "web-beta-family"
    ]
    assert terminal_rows[-1]["status"] == "blocked"
    assert terminal_rows[-1]["error_code"] == "REGRESSION_FAMILY_UNAVAILABLE"


def _run_without_event_loop(coroutine: Any) -> Any:
    try:
        coroutine.send(None)
    except StopIteration as finished:
        return finished.value
    raise AssertionError("offline fake unexpectedly yielded to an event loop")


def test_preflight_validates_session_without_opening_app_or_mutating(tmp_path, monkeypatch):
    request, context, browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "acct-7"}}
    )
    events = []
    run_dir = tmp_path / "run-1"
    run_dir.mkdir()
    journal = AgentActionJournal(run_dir, "web")

    _run_without_event_loop(run_beta(
        cookie="secret-cookie",
        expected_account_id="acct-7",
        preflight=True,
        record=lambda *event: events.append(event),
        journal=journal,
    ))

    journal_rows = [json.loads(line) for line in journal.path.read_text().splitlines()]
    assert [(row["action_type"], row["test_id"], row["step"], row.get("attempt"), row["status"])
            for row in journal_rows[1::2]] == [("check_session", "web-beta", 1, 1, "passed")]
    assert "secret-cookie" not in journal.path.read_text()
    assert "acct-7" not in journal.path.read_text()
    assert request.calls == ["https://beta.asktoby.pro/v1/auth/session"]
    assert context.cookies[0]["name"] == "__Host-toby_session"
    assert context.cookies[0]["value"] == "secret-cookie"
    assert context.cookies[0]["secure"] is True
    assert context.page_created is False
    assert context.closed
    assert events == [("session", "passed", events[0][2], None)]


@pytest.mark.parametrize("login", [False, True])
def test_profile_uses_dedicated_persistent_context_without_cookie_copy(tmp_path, monkeypatch, login):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    profile_dir = tmp_path / "TestForge" / "profiles" / "ask-toby-beta"
    if not login:
        profile_dir.mkdir(parents=True)
    request, context, browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "acct-7"}}
    )
    events = []
    asyncio.run(
        run_beta_profile(
            expected_account_id="acct-7", login=login, record=lambda *event: events.append(event)
        )
    )

    chromium = sys.modules["playwright.async_api"].async_playwright().chromium
    assert chromium.user_data_dir == str(tmp_path / "TestForge" / "profiles" / "ask-toby-beta")
    assert chromium.persistent_options == {
        "channel": "chromium",
        "headless": not login,
        "service_workers": "block",
    }
    assert request.calls == ["https://beta.asktoby.pro/v1/auth/session"]
    assert context.cookies == []
    assert context.closed
    assert len(context.pages) == int(login)
    if login:
        assert context.pages[0].visited == ["https://beta.asktoby.pro"]
    assert events[0][:2] == ("session", "passed")


def test_profile_preflight_blocks_when_login_has_not_created_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with pytest.raises(BetaRunError) as caught:
        asyncio.run(
            run_beta_profile(expected_account_id="acct-7", login=False, record=lambda *_: None)
        )

    assert caught.value.code == "PROFILE_MISSING"
    assert caught.value.blocked is True


def test_cdp_guard_checks_every_paused_request_including_redirect_destination():
    context = _Context(_Request(_Response({})))
    page = _Page()
    guard = _BrowserGuard()
    _run_without_event_loop(guard.attach(context, page))

    assert context.protocol.sent == [("Fetch.enable", {})]
    handler = context.protocol.listeners["Fetch.requestPaused"]
    _run_without_event_loop(
        handler({"requestId": "first", "request": {"url": "https://beta.asktoby.pro/start"}})
    )
    _run_without_event_loop(
        handler({"requestId": "redirect", "request": {"url": "https://evil.example/target"}})
    )

    assert context.protocol.sent[1:] == [
        ("Fetch.continueRequest", {"requestId": "first"}),
        (
            "Fetch.failRequest",
            {"requestId": "redirect", "errorReason": "BlockedByClient"},
        ),
    ]
    assert guard.failure == "ORIGIN_BLOCKED"


@pytest.mark.parametrize(
    "text",
    [
        "АЛТ — 25 Ед/л",
        "ALT is 25.0",
        "25 Ед/л, значение ALT",
        "ALT: 25,00",
    ],
)
def test_alt_value_accepts_associated_exact_25(text):
    assert _matches_expected_alt(text)


@pytest.mark.parametrize(
    "text",
    [
        "АЛТ — 25,9 Ед/л",
        "ALT: 125; unrelated result 25",
        "АЛТ 125 Ед/л, либо 25 — референс",
        "Дисклеймер: не диагноз. 25 — пример. Показатель ALT не указан.",
    ],
)
def test_alt_value_rejects_nonmatching_or_unrelated_25(text):
    assert not _matches_expected_alt(text)


def test_wrong_account_fails_closed_before_opening_app(monkeypatch):
    request, context, browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "someone-else"}}
    )

    events = []
    with pytest.raises(BetaRunError) as caught:
        _run_without_event_loop(run_beta(
            cookie="secret-cookie",
            expected_account_id="acct-7",
            preflight=False,
            record=lambda *event: events.append(event),
        ))

    assert caught.value.code == "ACCOUNT_MISMATCH"
    assert caught.value.blocked is True
    assert len(request.calls) == 1
    assert context.page_created is False
    assert context.closed and browser.closed
    assert events == [("session", "blocked", events[0][2], "ACCOUNT_MISMATCH")]


@pytest.mark.parametrize(
    ("status", "expected_code"),
    [(401, "SESSION_UNAUTHORIZED"), (429, "RATE_LIMITED"), (503, "SESSION_UNAVAILABLE")],
)
def test_session_http_failure_is_blocked_without_opening_app(monkeypatch, status, expected_code):
    _, context, browser = _install_playwright(monkeypatch, {}, status)

    with pytest.raises(BetaRunError) as caught:
        _run_without_event_loop(run_beta(
            cookie="secret-cookie",
            expected_account_id="acct-7",
            preflight=False,
            record=lambda *_: None,
        ))

    assert caught.value.blocked is True
    assert caught.value.code == expected_code
    assert context.page_created is False
    assert context.closed and browser.closed


def test_profile_login_journals_each_session_poll_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    request, context, _browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "acct-7"}}
    )
    calls = []

    async def poll_session(url: str, **_: Any) -> _Response:
        calls.append(url)
        if len(calls) == 1:
            return _Response({}, 401)
        return _Response({"data": {"status": "active", "account_id": "acct-7"}})

    context.request.get = poll_session

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr("testforge.web_beta.asyncio.sleep", no_wait)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    journal = AgentActionJournal(run_dir, "web")
    asyncio.run(
        run_beta_profile(
            expected_account_id="acct-7", login=True, record=lambda *_: None, journal=journal
        )
    )

    rows = [json.loads(line) for line in journal.path.read_text().splitlines()]
    polls = [row for row in rows if row["action_type"] == "check_session"]
    assert [(row["attempt"], row["status"], row["step"]) for row in polls[1::2]] == [
        (1, "blocked", 3), (2, "passed", 5)
    ]
    raw = journal.path.read_text(encoding="utf-8")
    assert "acct-7" not in raw
    assert calls == ["https://beta.asktoby.pro/v1/auth/session"] * 2



def test_smoke_lock_contention_blocks_before_browser_mutation(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from testforge.account_lock import AccountRunBlocked, hold_test_account

    request, context, browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "acct-7"}}
    )
    events = []
    with hold_test_account("acct-7"):
        with pytest.raises(BetaRunError) as caught:
            asyncio.run(run_beta(
                cookie="secret-cookie",
                expected_account_id="acct-7",
                preflight=False,
                record=lambda *event: events.append(event),
            ))

    assert caught.value.code == AccountRunBlocked("ACCOUNT_IN_USE").code
    assert caught.value.blocked is True
    assert request.calls == ["https://beta.asktoby.pro/v1/auth/session"]
    assert context.page_created is False
    assert context.closed and browser.closed
    assert events[-1][0:2] == ("session", "blocked")


def test_other_account_proceeds_and_releases_lock_after_error(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from testforge.account_lock import hold_test_account

    request, context, browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "acct-8"}}
    )
    with hold_test_account("acct-7"):
        with pytest.raises(BetaRunError) as caught:
            asyncio.run(run_beta(
                cookie="secret-cookie",
                expected_account_id="acct-8",
                preflight=False,
                record=lambda *_: None,
            ))
    assert caught.value.code == "UPLOAD_FAILED"
    assert context.page_created is True
    assert context.pages[0].visited == ["https://beta.asktoby.pro/documents/upload"]
    assert context.closed and browser.closed
    with hold_test_account("acct-8"):
        pass


def test_profile_smoke_reuses_persistent_session_and_completes_upload_review_chat(tmp_path, monkeypatch):
    context, browser, page = _install_profile_smoke(tmp_path, monkeypatch)
    events = []
    run_dir = tmp_path / "run-w7"
    run_dir.mkdir()
    journal = AgentActionJournal(run_dir, "web")

    asyncio.run(
        run_beta_profile(
            expected_account_id="acct-7", login=False, smoke=True,
            record=lambda *event: events.append(event), journal=journal,
        )
    )

    chromium = sys.modules["playwright.async_api"].async_playwright().chromium
    assert chromium.user_data_dir == str(tmp_path / "TestForge" / "profiles" / "ask-toby-beta")
    assert chromium.persistent_options == {
        "channel": "chromium", "headless": True, "service_workers": "block"
    }
    assert context.request.calls == [
        "https://beta.asktoby.pro/v1/auth/session",
        "https://beta.asktoby.pro/v1/chat/replies/reply-1",
    ]
    assert context.cookies == []
    assert page.selected_file.endswith("lab_report_001_biochem_normal.pdf")
    assert page.visited == [
        "https://beta.asktoby.pro/documents/upload",
        "https://beta.asktoby.pro/reviews/review-1",
        "https://beta.asktoby.pro/chat",
    ]
    assert [event[:2] for event in events] == [
        ("session", "passed"), ("upload", "passed"),
        ("review", "passed"), ("chat", "passed"),
    ]
    journal_actions = [
        json.loads(line)["action_type"] for line in journal.path.read_text().splitlines()
    ]
    assert "check_answer" in journal_actions
    assert "assert_disclaimer" in journal_actions
    assert all(
        json.loads(line).get("test_id") == "web-beta"
        for line in journal.path.read_text().splitlines()
    )
    assert context.closed and browser.closed is False
    from testforge.account_lock import hold_test_account
    with hold_test_account("acct-7"):
        pass


def test_profile_smoke_expired_session_blocks_before_opening_app(tmp_path, monkeypatch):
    context, _browser, _page = _install_profile_smoke(tmp_path, monkeypatch, session_status=401)
    events = []

    with pytest.raises(BetaRunError) as caught:
        asyncio.run(
            run_beta_profile(
                expected_account_id="acct-7", login=False, smoke=True,
                record=lambda *event: events.append(event),
            )
        )

    assert caught.value.code == "SESSION_UNAUTHORIZED"
    assert events == [("session", "blocked", events[0][2], "SESSION_UNAUTHORIZED")]
    assert context.page_created is False
    assert context.cookies == []
    assert context.closed


def test_profile_smoke_does_not_accept_stale_matching_question_answer(tmp_path, monkeypatch):
    context, _browser, _page = _install_profile_smoke(
        tmp_path, monkeypatch, new_answer="Новый ответ без показателя. Это не диагноз."
    )
    events = []

    with pytest.raises(BetaRunError) as caught:
        asyncio.run(
            run_beta_profile(
                expected_account_id="acct-7", login=False, smoke=True,
                record=lambda *event: events.append(event),
            )
        )

    assert caught.value.code == "ALT_ANSWER_INVALID"
    assert events[-1][0:2] == ("chat", "failed")
    assert context.request.calls[-1].endswith("/v1/chat/replies/reply-1")
    assert context.closed


def test_profile_smoke_does_not_take_assistant_after_next_user_article(tmp_path, monkeypatch):
    context, _browser, _page = _install_profile_smoke(
        tmp_path,
        monkeypatch,
        new_answer="Новый ответ без показателя. Это не диагноз.",
        intervening_user=True,
    )
    events = []

    with pytest.raises(BetaRunError) as caught:
        asyncio.run(
            run_beta_profile(
                expected_account_id="acct-7", login=False, smoke=True,
                record=lambda *event: events.append(event),
            )
        )

    assert caught.value.code == "CHAT_REPLY_INVALID"
    assert events[-1][0:2] == ("chat", "failed")
    assert context.closed


def test_profile_smoke_account_lock_blocks_before_upload_and_closes_context(tmp_path, monkeypatch):
    from testforge.account_lock import AccountRunBlocked, hold_test_account

    context, _browser, _page = _install_profile_smoke(tmp_path, monkeypatch)
    events = []

    with hold_test_account("acct-7"):
        with pytest.raises(BetaRunError) as caught:
            asyncio.run(
                run_beta_profile(
                    expected_account_id="acct-7", login=False, smoke=True,
                    record=lambda *event: events.append(event),
                )
            )

    assert caught.value.code == AccountRunBlocked("ACCOUNT_IN_USE").code
    assert events[-1][0:2] == ("session", "blocked")
    assert context.page_created is False
    assert context.closed


def test_preflight_runs_while_mutating_smoke_lock_is_held(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from testforge.account_lock import hold_test_account

    _request, context, browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "acct-7"}}
    )
    with hold_test_account("acct-7"):
        _run_without_event_loop(run_beta(
            cookie="secret-cookie",
            expected_account_id="acct-7",
            preflight=True,
            record=lambda *_: None,
        ))
    assert context.page_created is False
    assert context.closed and browser.closed

def test_smoke_lock_released_after_cancellation(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from testforge.account_lock import hold_test_account

    _request, context, browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "acct-7"}}
    )
    page = _Page()

    async def cancel_navigation(url: str, **_: Any) -> None:
        page.visited.append(url)
        raise asyncio.CancelledError

    page.goto = cancel_navigation
    async def new_page() -> _Page:
        context.page_created = True
        context.pages.append(page)
        return page
    context.new_page = new_page
    monkeypatch.setattr("testforge.web_beta._BrowserGuard.attach", lambda *_: _async_noop())

    async def run_cancelled() -> None:
        with pytest.raises(asyncio.CancelledError):
            await run_beta(
                cookie="secret-cookie", expected_account_id="acct-7", preflight=False,
                record=lambda *_: None,
            )

    asyncio.run(run_cancelled())
    assert context.closed and browser.closed
    assert page.visited == ["https://beta.asktoby.pro/documents/upload"]
    with hold_test_account("acct-7"):
        pass


async def _async_noop() -> None:
    return None


def test_cli_reports_account_lock_contention_without_account_id(tmp_path, monkeypatch):
    from typer.testing import CliRunner
    from testforge.account_lock import hold_test_account
    from testforge.cli import app

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("E2E_SESSION_COOKIE", "secret-cookie")
    monkeypatch.setenv("E2E_EXPECTED_ACCOUNT_ID", "acct-7")
    _request, context, browser = _install_playwright(
        monkeypatch, {"data": {"status": "active", "account_id": "acct-7"}}
    )

    with hold_test_account("acct-7"):
        result = CliRunner().invoke(app, ["web", "--target", "beta"])

    assert result.exit_code == 2
    assert "ACCOUNT_IN_USE" in result.stdout
    assert "acct-7" not in result.stdout
    assert context.page_created is False
    assert context.closed and browser.closed
    report_path = next((tmp_path / "runs" / "web").glob("*/result.json"))
    report = __import__("json").loads(report_path.read_text(encoding="utf-8"))
    assert report["schema_version"] == 1
    assert report["overall_status"] == "blocked"
    assert report["steps"][-1]["code"] == "ACCOUNT_IN_USE"
    assert "acct-7" not in report_path.read_text(encoding="utf-8")
    journal_path = report_path.parent / "agent-actions.jsonl"
    journal_rows = [
        json.loads(line)
        for line in journal_path.read_text(encoding="utf-8").splitlines()
    ]
    assert journal_rows[-1]["error_code"] == "ACCOUNT_IN_USE"
    assert "acct-7" not in journal_path.read_text(encoding="utf-8")
    assert "secret-cookie" not in journal_path.read_text(encoding="utf-8")
