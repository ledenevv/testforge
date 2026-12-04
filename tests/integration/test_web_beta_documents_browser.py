from __future__ import annotations

from urllib.parse import urlsplit

import pytest

from testforge.web_beta_documents import check_archive, check_markers, check_review_ready


@pytest.mark.asyncio
async def test_document_suite_checks_real_locators_on_synthetic_offline_pages():
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as runtime:
        browser = await runtime.chromium.launch(headless=True)
        try:
            context = await browser.new_context()

            async def serve(route):
                parsed = urlsplit(route.request.url)
                if parsed.hostname != "ask-toby.test":
                    await route.abort()
                    return
                path = parsed.path
                pages = {
                    "/documents": (
                        '<a class="documents-row" href="/documents/doc-123">'
                        '<span class="documents-row__date">5 ноября 2026</span></a>'
                    ),
                    "/documents/doc-123": (
                        '<section role="region" aria-label="О документе">5 ноября 2026 '
                        '<a href="/reviews/batch-456">Открыть разбор</a></section>'
                    ),
                    "/reviews/batch-456": (
                        '<section role="region" aria-label="Резюме">Документы подборки</section>'
                    ),
                    "/markers": (
                        '<div class="ui-marker-list"><a href="/markers/glucose">Глюкоза</a></div>'
                        '<div class="ui-marker-list"><a href="/markers/alt">АЛТ</a></div>'
                    ),
                    "/markers/alt": (
                        '<section role="region" aria-label="Все измерения">'
                        '<article class="ui-timeline__item">'
                        '<time class="ui-timeline__date">5 ноября 2026</time>'
                        '<span class="ui-marker-history__value">58</span>'
                        '<a href="/documents/doc-123">Документ</a>'
                        '</article></section>'
                    ),
                }
                body = pages.get(path)
                if body is None:
                    await route.abort()
                    return
                await route.fulfill(
                    content_type="text/html; charset=utf-8",
                    body=body,
                )

            await context.route("**/*", serve)
            page = await context.new_page()

            await check_archive(
                page,
                base_url="https://ask-toby.test",
                review_url="https://ask-toby.test/reviews/batch-456",
                document_id="doc-123",
            )
            await page.goto("https://ask-toby.test/reviews/batch-456")
            await check_review_ready(page)
            await check_markers(page, base_url="https://ask-toby.test", document_id="doc-123")

            assert page.url == "https://ask-toby.test/markers/alt"
        finally:
            await browser.close()
