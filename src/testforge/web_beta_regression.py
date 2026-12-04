"""Read-only checks for existing beta Web views."""

from __future__ import annotations

import re
from urllib.parse import urljoin

from testforge.web_beta import BetaRunError

CHECK_TIMEOUT_MS = 8_000
EMPTY_CHAT_TEXT = re.compile(r"^Здесь будет ваш разговор с Тоби")
EMPTY_MEMORY_TEXT = re.compile(r"^Пока Тоби ничего не запомнил")


def _url(base_url: str, path: str) -> str:
    return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))


async def _open_page(page, base_url: str, path: str, heading: str, error_code: str) -> None:
    try:
        await page.goto(_url(base_url, path), wait_until="domcontentloaded", timeout=CHECK_TIMEOUT_MS)
        await page.get_by_role("heading", name=heading, exact=True).wait_for(
            state="visible", timeout=CHECK_TIMEOUT_MS
        )
    except Exception:
        raise BetaRunError(error_code, blocked=False) from None


def _visible_switcher(page, name: str):
    return page.get_by_role(
        "button", name=re.compile(rf"^Чьи данные: {re.escape(name)}(?:\.|$)")
    ).and_(page.locator("button:visible")).first


async def _visible(locator, *, error_code: str) -> None:
    try:
        await locator.wait_for(state="visible", timeout=CHECK_TIMEOUT_MS)
    except Exception:
        raise BetaRunError(error_code, blocked=False) from None


async def check_chat_history(page, *, base_url: str) -> None:
    """Require a visible chat entry or the UI's explicit empty-history message."""
    await _open_page(page, base_url, "/chat", "Чат", "CHAT_HISTORY_FAILED")
    conversation = page.get_by_role("region", name="Разговор", exact=True)
    await _visible(conversation, error_code="CHAT_HISTORY_FAILED")
    messages = conversation.locator("article.ui-entry--user, article.ui-entry--assistant")
    empty = conversation.get_by_text(EMPTY_CHAT_TEXT)
    try:
        await messages.first.or_(empty).wait_for(state="visible", timeout=CHECK_TIMEOUT_MS)
        if await messages.count() > 0 and await messages.first.is_visible():
            return
        if await empty.is_visible():
            return
    except Exception:
        pass
    raise BetaRunError("CHAT_HISTORY_FAILED", blocked=False)


async def check_family(page, *, base_url: str) -> bool:
    """Open a close person's profile and return to self using public UI controls."""
    await _open_page(page, base_url, "/family", "Близкие", "FAMILY_FAILED")
    family = page.get_by_role("region", name="Список близких", exact=True)
    await _visible(family, error_code="FAMILY_FAILED")
    cards = family.get_by_role("article")
    await _visible(cards.first, error_code="FAMILY_FAILED")

    names = []
    try:
        for index in range(await cards.count()):
            card = cards.nth(index)
            await card.wait_for(state="visible", timeout=CHECK_TIMEOUT_MS)
            name = (await card.get_by_role("heading", level=2).inner_text()).strip()
            if name:
                names.append(name)
    except Exception:
        raise BetaRunError("FAMILY_FAILED", blocked=False) from None
    other = next((name for name in names if name != "Я"), None)
    if other is None and "Я" in names:
        return False
    if "Я" not in names:
        raise BetaRunError("FAMILY_FAILED", blocked=False)

    self_card = family.get_by_role("article", name="Я", exact=True)
    await _visible(self_card, error_code="FAMILY_FAILED")
    await self_card.get_by_role("button", name="Открыть: Я", exact=True).click(
        timeout=CHECK_TIMEOUT_MS
    )
    await _visible(page.get_by_role("heading", name="Главная", exact=True), error_code="FAMILY_FAILED")
    await _visible(_visible_switcher(page, "Я"), error_code="FAMILY_FAILED")
    try:
        await page.go_back(timeout=CHECK_TIMEOUT_MS, wait_until="domcontentloaded")
    except Exception:
        raise BetaRunError("FAMILY_FAILED", blocked=False) from None
    family = page.get_by_role("region", name="Список близких", exact=True)
    await _visible(family, error_code="FAMILY_FAILED")

    # Opening a person profile calls SubjectProvider.select, which only changes tab state.
    relative = family.get_by_role("article", name=other, exact=True)
    await relative.get_by_role("button", name=f"Открыть: {other}", exact=True).click(
        timeout=CHECK_TIMEOUT_MS
    )
    await _visible(page.get_by_role("heading", name="Главная", exact=True), error_code="FAMILY_FAILED")
    selected_relative = _visible_switcher(page, other)
    await _visible(selected_relative, error_code="FAMILY_FAILED")

    try:
        await page.go_back(timeout=CHECK_TIMEOUT_MS, wait_until="domcontentloaded")
    except Exception:
        raise BetaRunError("FAMILY_FAILED", blocked=False) from None
    await _visible(page.get_by_role("region", name="Список близких", exact=True), error_code="FAMILY_FAILED")
    self_card = page.get_by_role("article", name="Я", exact=True)
    await _visible(self_card, error_code="FAMILY_FAILED")
    await self_card.get_by_role("button", name="Открыть: Я", exact=True).click(
        timeout=CHECK_TIMEOUT_MS
    )
    await _visible(page.get_by_role("heading", name="Главная", exact=True), error_code="FAMILY_FAILED")
    selected_self = _visible_switcher(page, "Я")
    await _visible(selected_self, error_code="FAMILY_FAILED")
    return True


async def check_profile_memory(page, *, base_url: str) -> None:
    """Check memory/questionnaire views and cancel the read-only edit form."""
    await _open_page(page, base_url, "/memory", "Профиль и память", "PROFILE_MEMORY_FAILED")
    memory = page.get_by_role("region", name="Что Тоби помнит", exact=True)
    questionnaire = page.get_by_role("region", name="Анкета", exact=True)
    await _visible(memory, error_code="PROFILE_MEMORY_FAILED")
    await _visible(questionnaire, error_code="PROFILE_MEMORY_FAILED")

    facts = page.get_by_role("list", name="Действующие факты", exact=True).get_by_role("listitem")
    empty = memory.get_by_text(EMPTY_MEMORY_TEXT)
    try:
        await facts.first.or_(empty).wait_for(state="visible", timeout=CHECK_TIMEOUT_MS)
        if not (await facts.count() > 0 and await facts.first.is_visible()) and not await empty.is_visible():
            raise BetaRunError("PROFILE_MEMORY_FAILED", blocked=False)
    except BetaRunError:
        raise
    except Exception:
        raise BetaRunError("PROFILE_MEMORY_FAILED", blocked=False) from None

    try:
        await page.get_by_role("button", name="Изменить анкету", exact=True).click(
            timeout=CHECK_TIMEOUT_MS
        )
        form = page.get_by_role("form", name="Редактирование анкеты", exact=True)
        await form.wait_for(state="visible", timeout=CHECK_TIMEOUT_MS)
        for label in ("Год рождения", "Рост, см", "Вес, кг", "Хронические состояния и препараты"):
            await form.get_by_role("textbox", name=label, exact=True).wait_for(
                state="visible", timeout=CHECK_TIMEOUT_MS
            )
        await form.get_by_role("combobox", name="Пол", exact=True).wait_for(
            state="visible", timeout=CHECK_TIMEOUT_MS
        )
        await form.get_by_role("button", name="Отмена", exact=True).click(
            timeout=CHECK_TIMEOUT_MS
        )
        await form.wait_for(state="hidden", timeout=CHECK_TIMEOUT_MS)
    except Exception:
        raise BetaRunError("PROFILE_MEMORY_FAILED", blocked=False) from None
