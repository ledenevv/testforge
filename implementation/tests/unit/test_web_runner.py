import pytest

from testforge.web_suites.models import WebTest
from testforge.web_suites.profiles import WebProfile
from testforge.web_suites.runner import _allowed_navigation, _run_test, run_tests


@pytest.fixture
def profile():
    return WebProfile(
        id="demo",
        base_url="http://127.0.0.1:8765",
        allowed_origins=["http://127.0.0.1:8765"],
        allowed_paths=["/", "/search"],
    )


def _test(test_id):
    return WebTest.model_validate({
        "id": test_id,
        "title": test_id,
        "steps": [
            {"action": "goto", "path": "/"},
            {"action": "assert_url", "path": "/"},
        ],
    })


def test_navigation_path_and_resource_origin_policies_are_distinct(profile):
    assert _allowed_navigation("http://127.0.0.1:8765/search", profile)
    assert not _allowed_navigation("http://127.0.0.1:8765/other", profile)
    assert not _allowed_navigation("http://127.0.0.1:8766/", profile)
    assert not _allowed_navigation("http://127.0.0.1:8765/search?q=x", profile)


@pytest.mark.asyncio
async def test_old_playwright_blocks_run_and_skips_remaining(monkeypatch, profile):
    import importlib.metadata

    monkeypatch.setattr(importlib.metadata, "version", lambda _: "1.47.0")
    tests = [_test("first"), _test("second")]

    results = await run_tests(profile, tests)

    assert [row["status"] for row in results] == ["blocked", "skipped"]
    assert results[0]["code"] == "PLAYWRIGHT_VERSION_UNSUPPORTED"
    assert results[1]["code"] == "PREREQUISITE_BLOCKED"


class _Span:
    def __init__(self, row):
        self.row = row

    def finish(self, status="passed", *, error_code=None):
        self.row.update(status=status, error_code=error_code)


class _Journal:
    def __init__(self):
        self.rows = []

    def start(self, action_type, *, test_id=None, step=None, attempt=None):
        row = {"action_type": action_type, "test_id": test_id, "step": step}
        self.rows.append(row)
        return _Span(row)


@pytest.mark.asyncio
async def test_run_test_journals_step_failure_without_recording_raw_values(monkeypatch, profile):
    import testforge.web_suites.runner as runner_module

    journal = _Journal()
    test = WebTest.model_validate({"id": "first", "title": "First", "steps": [
        {"action": "goto", "path": "/"},
        {"action": "assert_text", "locator": {"kind": "text", "value": "private-value"},
         "text": "private-value"},
    ]})

    class Session:
        def on(self, *_): pass
        async def send(self, *_): pass
    class Page:
        def on(self, *_): pass
        async def new_cdp_session(self): return Session()
    class Context:
        async def new_page(self): return Page()
        async def new_cdp_session(self, _page): return Session()
        async def close(self): pass
    class Browser:
        async def new_context(self, **_): return Context()
        async def close(self): pass
    class Chromium:
        async def launch(self): return Browser()
    class Playwright:
        chromium = Chromium()

    async def fake_step(_page, step, _profile):
        if step.action == "assert_text":
            raise AssertionError("private-value")
    monkeypatch.setattr(runner_module, "_step", fake_step)

    result = await _run_test(Playwright(), profile, test, journal=journal)

    assert result["code"] == "ASSERTION_FAILED"
    assert [(row["action_type"], row["step"], row["status"], row.get("error_code"))
            for row in journal.rows] == [
        ("goto", 1, "passed", None),
        ("assert_text", 2, "failed", "ASSERTION_FAILED"),
    ]
