from __future__ import annotations

import re

import pytest

from testforge.web_beta import BetaRunError
from testforge.web_beta_regression import check_chat_history, check_family, check_profile_memory


class Locator:
    def __init__(self, page, kind, name="", index=None):
        self.page, self.kind, self.name, self.index = page, kind, name, index

    def _matches(self, pattern, value):
        return bool(pattern.search(value)) if hasattr(pattern, "search") else pattern == value

    @property
    def first(self):
        return self.nth(0)

    def nth(self, index):
        kind = "family_card" if self.kind == "family_cards" else self.kind
        name = self.page.people[index] if self.kind == "family_cards" else self.name
        return Locator(self.page, kind, name, index)

    def or_(self, other):
        return Locator(self.page, "or", (self, other))

    def and_(self, other):
        return Locator(self.page, "and", (self, other))

    def get_by_role(self, role, name=None, exact=False, level=None):
        value = name or ""
        if role == "article" and self.kind == "region":
            return Locator(self.page, "chat_articles")
        if role == "article" and self.kind == "region_family":
            return Locator(self.page, "family_card" if value else "family_cards", value)
        if role == "heading" and self.kind == "family_card":
            return Locator(self.page, "family_heading", index=self.index)
        if role == "button" and self.kind == "family_card":
            index = self.index if self.index is not None else self.page.people.index(self.name)
            return Locator(self.page, "open_person", name=f"Открыть: {self.page.people[index]}", index=index)
        if role == "listitem" and self.kind == "facts_list":
            return Locator(self.page, "fact_items")
        if self.kind == "memory_form" and role in {"textbox", "combobox", "button"}:
            return Locator(self.page, "form_control", name=value)
        return Locator(self.page, "generic", value)

    def locator(self, selector):
        return Locator(self.page, "chat_articles" if "article.ui-entry" in selector else "generic", selector)

    def get_by_text(self, text, exact=False):
        if self.page._matches(text, "Здесь будет ваш разговор с Тоби…"):
            return Locator(self.page, "empty_chat", text)
        if self.page._matches(text, "Пока Тоби ничего не запомнил. Здесь будут факты и анкета."):
            return Locator(self.page, "empty_memory", text)
        return Locator(self.page, "text", text)

    async def count(self):
        if self.kind == "or":
            return int(self.page.is_visible(self.name[0]) or self.page.is_visible(self.name[1]))
        if self.kind == "and":
            return int(self.page.is_visible(self.name[0]) and self.page.is_visible(self.name[1]))
        if self.kind == "chat_articles":
            return 1 if self.page.chat == "history" else 0
        if self.kind == "empty_chat":
            return 1 if self.page.chat == "empty" else 0
        if self.kind == "fact_items":
            return 2 if self.page.memory == "facts" else 0
        if self.kind == "empty_memory":
            return 1 if self.page.memory == "empty" else 0
        if self.kind == "family_cards":
            return len(self.page.people)
        if self.kind == "family_card":
            return int(self.name in self.page.people)
        if self.kind == "memory_form":
            return int(self.page.form_open)
        return int(self.page.is_visible(self))

    async def is_visible(self):
        return self.page.is_visible(self)

    async def wait_for(self, *, state="visible", timeout=0):
        visible = self.page.is_visible(self)
        if (state == "visible" and not visible) or (state == "hidden" and visible):
            raise TimeoutError(f"{self.kind} not {state}")

    async def inner_text(self):
        if self.kind == "family_heading":
            return self.page.people[self.index]
        if self.kind == "open_person":
            return self.name.removeprefix("Открыть: ")
        return self.name

    async def get_attribute(self, name):
        if self.kind == "person_switcher" and name == "aria-label":
            return f"Чьи данные: {self.page.selected_person}. Сменить человека"
        return None

    async def click(self, **kwargs):
        if self.kind == "open_person":
            self.page.selected_person = self.page.people[self.index]
            self.page.selection_history.append(self.page.selected_person)
            self.page.url = "https://beta.example/"
        elif self.kind == "edit_button":
            self.page.form_open = True
        elif self.kind == "form_control" and self.name == "Отмена":
            self.page.form_open = False
        elif self.kind == "form_control":
            self.page.mutations.append(self.name)


class Page:
    def __init__(self, *, chat="history", people=None, memory="facts", error=False):
        self.chat = chat
        self.people = ["Я", "Ирина"] if people is None else people
        self.selected_person = "Я"
        self.memory = memory
        self.error = error
        self.form_open = False
        self.selection_history = []
        self.mutations = []
        self.url = ""
        self.visited = []

    def is_visible(self, locator):
        if locator.kind == "or":
            return self.is_visible(locator.name[0]) or self.is_visible(locator.name[1])
        if locator.kind == "and":
            return self.is_visible(locator.name[0]) and self.is_visible(locator.name[1])
        if locator.kind in {"heading", "region", "region_family"}:
            return not self.error
        if locator.kind == "chat_articles":
            return self.chat == "history"
        if locator.kind == "empty_chat":
            return self.chat == "empty"
        if locator.kind == "fact_items":
            return self.memory == "facts"
        if locator.kind == "empty_memory":
            return self.memory == "empty"
        if locator.kind == "family_cards":
            return bool(self.people)
        if locator.kind == "family_card":
            return self.people[locator.index] == locator.name if locator.index is not None else locator.name in self.people
        if locator.kind == "person_switcher":
            return self.url.endswith("/") and self._matches(locator.name, f"Чьи данные: {self.selected_person}. Сменить человека")
        if locator.kind == "memory_form":
            return self.form_open
        if locator.kind == "visible_switcher_filter":
            return self.url.endswith("/")
        if locator.kind == "generic" and locator.name == "button:visible":
            return self.url.endswith("/")
        if locator.kind in {"edit_button", "form_control"}:
            return not self.error and (locator.kind != "form_control" or self.form_open)
        return False

    def _matches(self, pattern, value):
        return bool(pattern.search(value)) if hasattr(pattern, "search") else pattern == value

    async def goto(self, url, **kwargs):
        self.url = url
        self.visited.append(url)

    async def go_back(self, **kwargs):
        self.url = "https://beta.example/family"

    def get_by_role(self, role, name=None, exact=False, level=None):
        value = name or ""
        if role == "heading":
            kind = "heading"
        elif role == "region" and value == "Разговор":
            kind = "region"
        elif role == "region" and value == "Список близких":
            kind = "region_family"
        elif role == "region" and value in {"Что Тоби помнит", "Анкета"}:
            kind = "region"
        elif role == "list" and value == "Действующие факты":
            kind = "facts_list"
        elif role == "button" and value == "Изменить анкету":
            kind = "edit_button"
        elif role == "form" and value == "Редактирование анкеты":
            kind = "memory_form"
        elif role == "button" and hasattr(value, "pattern") and value.pattern.startswith("^Чьи данные:"):
            kind = "person_switcher"
        elif role == "button" and isinstance(value, str) and value.startswith("Чьи данные:"):
            kind = "person_switcher"
        elif role == "button" and value == "Отмена":
            kind = "form_control"
        elif role == "button" and isinstance(value, str) and value.startswith("Открыть: "):
            kind = "open_person"
        elif role == "article":
            kind = "family_card"
        else:
            kind = "generic"
        if kind == "family_card" and value:
            return Locator(self, kind, value)
        return Locator(self, kind, value)

    def get_by_text(self, text, exact=False):
        if self._matches(text, "Здесь будет ваш разговор с Тоби…"):
            kind = "empty_chat"
        elif self._matches(text, "Пока Тоби ничего не запомнил. Здесь будут факты и анкета."):
            kind = "empty_memory"
        else:
            kind = "text"
        return Locator(self, kind, text)

    def locator(self, selector):
        return Locator(self, "visible_switcher_filter" if selector == "button:visible" else "generic", selector)


@pytest.mark.parametrize("chat", ["history", "empty"])
async def test_chat_history_accepts_visible_messages_or_confirmed_empty_state(chat):
    page = Page(chat=chat)
    await check_chat_history(page, base_url="https://beta.example/")
    assert page.visited == ["https://beta.example/chat"]


@pytest.mark.parametrize("page", [Page(chat="loading"), Page(error=True)])
async def test_chat_history_rejects_loading_or_error(page):
    with pytest.raises(BetaRunError, match="CHAT_HISTORY_FAILED"):
        await check_chat_history(page, base_url="https://beta.example")


async def test_family_opens_close_profile_and_returns_to_self():
    page = Page()
    assert await check_family(page, base_url="https://beta.example") is True
    assert page.selected_person == "Я"
    assert page.selection_history == ["Я", "Ирина", "Я"]


async def test_family_returns_false_when_only_self_is_available():
    assert await check_family(Page(people=["Я"]), base_url="https://beta.example") is False


async def test_family_rejects_page_error():
    with pytest.raises(BetaRunError, match="FAMILY_FAILED"):
        await check_family(Page(error=True), base_url="https://beta.example")


@pytest.mark.parametrize("memory", ["facts", "empty"])
async def test_profile_memory_checks_sections_and_cancels_questionnaire_form(memory):
    page = Page(memory=memory)
    await check_profile_memory(page, base_url="https://beta.example")
    assert page.form_open is False
    assert page.visited == ["https://beta.example/memory"]


@pytest.mark.parametrize("page", [Page(memory="loading"), Page(error=True)])
async def test_profile_memory_rejects_loading_or_error(page):
    with pytest.raises(BetaRunError, match="PROFILE_MEMORY_FAILED"):
        await check_profile_memory(page, base_url="https://beta.example")


async def test_profile_memory_cancel_does_not_issue_mutation():
    page = Page(memory="facts")
    await check_profile_memory(page, base_url="https://beta.example")
    assert page.mutations == []
