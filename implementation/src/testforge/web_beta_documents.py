"""Deterministic browser assertions for document archive and marker history."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urljoin, urlsplit

EXPECTED_DATE = "5 ноября 2026"
EXPECTED_ALT = Decimal("58")
WAIT_MS = 15_000
_ALT = re.compile(r"\b(?:ALT|АЛТ)\b", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\d.,])\d+(?:[.,]\d+)?(?![\d.,])")


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urlsplit(url)
    return parsed.scheme.lower(), (parsed.hostname or "").lower(), parsed.port


def _path(url: str) -> str:
    return urlsplit(url).path


def _same_origin(url: str, base_url: str) -> bool:
    return _origin(url) == _origin(base_url)


async def _visible(locator: Any) -> bool:
    await locator.wait_for(state="visible", timeout=WAIT_MS)
    if await locator.count() == 0 or not await locator.first.is_visible():
        raise AssertionError("expected browser element is not visible")
    return True


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _has_expected_date(text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(EXPECTED_DATE)}(?!\w)", text) is not None


async def _text(locator: Any) -> str:
    return " ".join((await locator.inner_text()).split())


async def check_review_ready(page: Any) -> None:
    """Wait for the review summary rendered only after review data is ready."""
    summary = page.get_by_role("region", name="Резюме", exact=True)
    await _visible(summary)


async def check_archive(page: Any, *, base_url: str, review_url: str, document_id: str) -> None:
    """Verify the uploaded document's exact archive row and linked review."""
    expected_review = urljoin(f"{base_url.rstrip('/')}/", review_url)
    _require(_same_origin(expected_review, base_url), "review URL is outside the configured origin")
    _require(bool(re.fullmatch(r"/reviews/[A-Za-z0-9_-]+", _path(expected_review))), "invalid review route")

    await page.goto(urljoin(f"{base_url.rstrip('/')}/", "documents"), wait_until="domcontentloaded")
    row_href = f"/documents/{document_id}"
    row = page.locator(f'a.documents-row[href="{row_href}"]')
    await _visible(row)
    dates = row.locator(".documents-row__date")
    await _visible(dates)
    _require(_has_expected_date(await _text(dates)), "archive row has the wrong document date")

    await row.click()
    detail_url = urljoin(f"{base_url.rstrip('/')}/", row_href)
    await page.wait_for_url(detail_url)
    _require(_same_origin(page.url, base_url) and _path(page.url) == row_href, "archive opened another document")

    about = page.get_by_role("region", name="О документе")
    await _visible(about)
    _require(_has_expected_date(await _text(about)), "document detail has the wrong document date")
    review_link = about.locator(f'a[href="{_path(expected_review)}"]')
    await _visible(review_link)


async def _find_alt_link(page: Any, base_url: str) -> tuple[Any, str]:
    marker_list = page.locator(".ui-marker-list")
    await _visible(marker_list.first)
    links = await marker_list.locator("a").all()
    for link in links:
        if not await link.is_visible():
            continue
        name = await _text(link)
        if not _ALT.search(name):
            continue
        href = await link.get_attribute("href")
        if not href:
            continue
        absolute = urljoin(f"{base_url.rstrip('/')}/", href)
        route = _path(absolute)
        if _same_origin(absolute, base_url) and re.fullmatch(r"/markers/[A-Za-z0-9_-]+", route):
            return link, route
    raise AssertionError("ALT marker is missing from the visible marker list")


def _number(text: str) -> Decimal | None:
    match = _NUMBER.search(text.replace("\u00a0", " "))
    if not match:
        return None
    try:
        return Decimal(match.group().replace(",", "."))
    except InvalidOperation:
        return None


async def check_markers(page: Any, *, base_url: str, document_id: str) -> None:
    """Verify ALT 58 on 5 November 2026 for this exact source document."""
    await page.goto(urljoin(f"{base_url.rstrip('/')}/", "markers"), wait_until="domcontentloaded")
    link, marker_path = await _find_alt_link(page, base_url)
    await link.click()
    await page.wait_for_url(urljoin(f"{base_url.rstrip('/')}/", marker_path))
    _require(_same_origin(page.url, base_url) and _path(page.url) == marker_path, "ALT link left the expected marker route")

    history = page.get_by_role("region", name="Все измерения")
    await _visible(history)
    items = await history.locator(".ui-timeline__item").all()
    expected_source = f"/documents/{document_id}"
    for item in items:
        source = item.locator(f'a[href="{expected_source}"]')
        if await source.count() == 0:
            continue
        date = item.locator(".ui-timeline__date")
        value = item.locator(".ui-marker-history__value")
        if not await _visible(date) or not await _visible(value) or not await _visible(source):
            continue
        if not _has_expected_date(await _text(date)):
            continue
        if _number(await _text(value)) == EXPECTED_ALT:
            return
    raise AssertionError("ALT 58 on 5 November 2026 is not linked to the uploaded document")
