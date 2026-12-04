from __future__ import annotations

import pytest
from urllib.parse import parse_qs, urlsplit

from testforge.web_beta_regression import check_chat_history, check_family, check_profile_memory


@pytest.mark.asyncio
async def test_regression_suite_uses_real_locators_on_synthetic_offline_pages():
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as runtime:
        browser = await runtime.chromium.launch(headless=True)
        try:
            context = await browser.new_context()
            mutation_methods = []

            async def serve(route):
                parsed = urlsplit(route.request.url)
                if parsed.hostname != "ask-toby.test":
                    await route.abort()
                    return
                if route.request.method != "GET":
                    mutation_methods.append(route.request.method)
                    await route.fulfill(status=204, body="")
                    return

                if parsed.path == "/chat":
                    body = (
                        '<h1>Чат</h1>'
                        '<section role="region" aria-label="Разговор">'
                        '<article class="ui-entry--assistant">Привет</article></section>'
                    )
                elif parsed.path == "/family":
                    body = (
                        '<h1>Близкие</h1>'
                        '<section role="region" aria-label="Список близких">'
                        '<article aria-label="Я"><h2>Я</h2><a role="button" href="/?subject=self">'
                        'Открыть: Я</a></article>'
                        '<article aria-label="Ирина"><h2>Ирина</h2><a role="button" href="/?subject=relative">'
                        'Открыть: Ирина</a></article></section>'
                    )
                elif parsed.path == "/":
                    subject = parse_qs(parsed.query).get("subject", ["self"])[0]
                    visible_name = "Ирина" if subject == "relative" else "Я"
                    body = (
                        '<h1>Главная</h1><button aria-label="Чьи данные: '
                        f'{visible_name}. Сменить человека">{visible_name}</button>'
                    )
                elif parsed.path == "/memory":
                    body = (
                        '<h1>Профиль и память</h1>'
                        '<section role="region" aria-label="Что Тоби помнит">'
                        '<h2>Действующие факты</h2><ul aria-label="Действующие факты">'
                        '<li>Синтетический факт</li></ul></section>'
                        '<section role="region" aria-label="Анкета">'
                        '<button id="edit">Изменить анкету</button></section>'
                        '<script>document.querySelector("#edit").onclick=()=>{'
                        'const form=document.createElement("form");'
                        'form.setAttribute("aria-label","Редактирование анкеты");'
                        'form.innerHTML=`<label>Год рождения<input></label>'
                        '<label>Рост, см<input></label><label>Вес, кг<input></label>'
                        '<label>Хронические состояния и препараты<textarea></textarea></label>'
                        '<label>Пол<select><option>Не указан</option></select></label>'
                        '<button type="button" id="cancel">Отмена</button>'
                        '<button type="button" id="save">Сохранить</button>`;'
                        'document.body.append(form);'
                        'form.querySelector("#cancel").onclick=()=>form.remove();'
                        'form.querySelector("#save").onclick=()=>fetch("/api/questionnaire",{method:"PUT"});'
                        '};</script>'
                    )
                else:
                    await route.abort()
                    return
                await route.fulfill(content_type="text/html; charset=utf-8", body=body)

            await context.route("**/*", serve)
            page = await context.new_page()

            await check_chat_history(page, base_url="https://ask-toby.test")
            assert await check_family(page, base_url="https://ask-toby.test") is True
            assert await page.get_by_role(
                "button", name="Чьи данные: Я. Сменить человека", exact=True
            ).is_visible()
            await check_profile_memory(page, base_url="https://ask-toby.test")

            assert mutation_methods == []
            assert page.url == "https://ask-toby.test/memory"
        finally:
            await browser.close()
