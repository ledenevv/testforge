from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from testforge import web_beta_documents
from testforge.web_beta_documents import check_archive, check_markers


def _run(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("offline browser fake unexpectedly suspended")


@dataclass
class _Node:
    text: str = ""
    href: str | None = None
    visible: bool = True
    children: dict[str, list[_Node]] = field(default_factory=dict)

    async def is_visible(self):
        return self.visible

    async def inner_text(self):
        return self.text

    async def get_attribute(self, name):
        return self.href if name == "href" else None

    async def count(self):
        return 1

    async def click(self):
        return None

    async def wait_for(self, **kwargs):
        return None


class _Locator:
    def __init__(self, nodes=(), *, page=None, selector=""):
        self.nodes = list(nodes)
        self.page = page
        self.selector = selector

    def locator(self, selector):
        if self.selector == ".ui-marker-list" and selector == "a":
            return self.page.select(".ui-marker-list a")
        if self.selector == "role:region:Все измерения" and self.nodes:
            return _Locator(self.nodes[0].children.get(selector, []), page=self.page, selector=selector)
        if self.selector == ".ui-timeline__item" and self.nodes:
            return _Locator(self.nodes[0].children.get(selector, []), page=self.page, selector=selector)
        return self.page.select(selector)

    def get_by_role(self, role, *, name=None, exact=False):
        return self.page.select(f"role:{role}:{name}")

    def nth(self, index):
        return _Locator(self.nodes[index:index + 1], page=self.page, selector=self.selector)

    @property
    def first(self):
        return self.nth(0)

    async def count(self):
        return len(self.nodes)

    async def is_visible(self):
        return bool(self.nodes) and self.nodes[0].visible

    async def inner_text(self):
        return self.nodes[0].text

    async def get_attribute(self, name):
        return self.nodes[0].href if self.nodes else None

    async def click(self):
        return None

    async def wait_for(self, **kwargs):
        self.page.waited.append((self.selector, kwargs))
        return None

    async def all(self):
        return [_Locator([node], page=self.page, selector=self.selector) for node in self.nodes]


class _Page:
    def __init__(self, routes, *, url="https://beta.asktoby.pro"):
        self.routes = routes
        self.url = url
        self.visited = []
        self.waited = []

    async def goto(self, url, **kwargs):
        self.visited.append(url)
        self.url = url

    async def wait_for_url(self, url, **kwargs):
        self.url = url

    def select(self, selector):
        return _Locator(self.routes.get(selector, []), page=self, selector=selector)

    def locator(self, selector):
        return self.select(selector)

    def get_by_role(self, role, *, name=None, exact=False):
        return self.select(f"role:{role}:{name}")

    def get_by_text(self, text, *, exact=False):
        return self.select(f"text:{text}:{exact}")


def _archive_page(document_id="doc-123", review_id="batch-456"):
    return _Page({
        f'a.documents-row[href="/documents/{document_id}"]': [_Node(text="5 ноября 2026")],
        ".documents-row__date": [_Node(text="5 ноября 2026")],
        'a[href="/reviews/' + review_id + '"]': [_Node(text="Открыть разбор", href=f"/reviews/{review_id}")],
        "role:region:О документе": [_Node(text="О документе 5 ноября 2026")],
    })


def test_archive_matches_exact_document_and_review_link():
    page = _archive_page()

    _run(check_archive(
        page,
        base_url="https://beta.asktoby.pro",
        review_url="https://beta.asktoby.pro/reviews/batch-456",
        document_id="doc-123",
    ))

    assert page.visited == ["https://beta.asktoby.pro/documents"]
    assert page.url.endswith("/documents/doc-123")
    assert (f'a.documents-row[href="/documents/doc-123"]', {"state": "visible", "timeout": 15_000}) in page.waited


def test_archive_rejects_review_link_for_another_batch():
    page = _archive_page(review_id="other-batch")

    with pytest.raises(AssertionError):
        _run(check_archive(
            page,
            base_url="https://beta.asktoby.pro",
            review_url="https://beta.asktoby.pro/reviews/batch-456",
            document_id="doc-123",
        ))


def test_archive_rejects_same_date_row_for_another_document():
    page = _archive_page(document_id="other-doc")

    with pytest.raises(AssertionError):
        _run(check_archive(
            page,
            base_url="https://beta.asktoby.pro",
            review_url="https://beta.asktoby.pro/reviews/batch-456",
            document_id="doc-123",
        ))


def _marker_page(*, value="58", date="5 ноября 2026", document_id="doc-123"):
    item = _Node(children={
        ".ui-timeline__date": [_Node(text=date)],
        ".ui-marker-history__value": [_Node(text=value)],
        f'a[href="/documents/{document_id}"]': [_Node(text="Документ", href=f"/documents/{document_id}")],
    })
    history = _Node(text="Все измерения", children={".ui-timeline__item": [item]})
    return _Page({
        ".ui-marker-list": [_Node(text="Маркеры")],
        ".ui-marker-list a": [_Node(text="АЛТ", href="/markers/alt")],
        'a[href="/markers/alt"]': [_Node(text="АЛТ", href="/markers/alt")],
        "role:region:Все измерения": [history],
    })


def test_markers_checks_alt_value_date_and_source_document():
    page = _marker_page()

    _run(check_markers(page, base_url="https://beta.asktoby.pro", document_id="doc-123"))

    assert page.visited == ["https://beta.asktoby.pro/markers"]


@pytest.mark.parametrize(
    ("value", "date", "document_id"),
    [("59", "5 ноября 2026", "doc-123"), ("58", "6 ноября 2026", "doc-123"),
     ("58", "5 ноября 2026", "other-doc")],
)
def test_markers_reject_wrong_value_date_or_source(value, date, document_id):
    page = _marker_page(value=value, date=date, document_id=document_id)

    with pytest.raises(AssertionError):
        _run(check_markers(page, base_url="https://beta.asktoby.pro", document_id="doc-123"))


def test_markers_skip_old_matching_value_and_accept_current_document():
    page = _marker_page()
    history = page.routes["role:region:Все измерения"][0]
    current_item = history.children[".ui-timeline__item"][0]
    history.children[".ui-timeline__item"] = [
        _Node(children={
            ".ui-timeline__date": [_Node(text="5 ноября 2026")],
            ".ui-marker-history__value": [_Node(text="58")],
            'a[href="/documents/old-doc"]': [_Node(text="Документ", href="/documents/old-doc")],
        }),
        current_item,
    ]

    _run(check_markers(page, base_url="https://beta.asktoby.pro", document_id="doc-123"))


def test_markers_fail_when_only_old_document_has_matching_value():
    page = _marker_page()
    history = page.routes["role:region:Все измерения"][0]
    history.children[".ui-timeline__item"] = [
        _Node(children={
            ".ui-timeline__date": [_Node(text="5 ноября 2026")],
            ".ui-marker-history__value": [_Node(text="58")],
            'a[href="/documents/old-doc"]': [_Node(text="Документ", href="/documents/old-doc")],
        }),
    ]

    with pytest.raises(AssertionError):
        _run(check_markers(page, base_url="https://beta.asktoby.pro", document_id="doc-123"))


def test_markers_rejects_date_value_and_source_split_across_rows():
    page = _marker_page()
    history = page.routes["role:region:Все измерения"][0]
    history.children[".ui-timeline__item"] = [
        _Node(children={
            ".ui-timeline__date": [_Node(text="5 ноября 2026")],
            ".ui-marker-history__value": [_Node(text="58")],
            'a[href="/documents/other-doc"]': [_Node(text="Документ", href="/documents/other-doc")],
        }),
        _Node(children={
            ".ui-timeline__date": [_Node(text="6 ноября 2026")],
            ".ui-marker-history__value": [_Node(text="58")],
            'a[href="/documents/doc-123"]': [_Node(text="Документ", href="/documents/doc-123")],
        }),
    ]

    with pytest.raises(AssertionError):
        _run(check_markers(page, base_url="https://beta.asktoby.pro", document_id="doc-123"))


def test_review_ready_waits_for_visible_review_summary_region():
    page = _Page({"role:region:Резюме": [_Node(text="Документы подборки")]})

    _run(web_beta_documents.check_review_ready(page))

    assert ("role:region:Резюме", {"state": "visible", "timeout": 15_000}) in page.waited


@pytest.mark.parametrize("state", ["main", "loading", "error"])
def test_review_ready_rejects_generic_main_loading_or_error(state):
    page = _Page({f"role:{state}": [_Node(text="Загрузка")]})

    with pytest.raises(AssertionError):
        _run(web_beta_documents.check_review_ready(page))
