# Память TestForge

## Продуктовый пилот и roadmap · 2026-12-07

- **Текущая точка:** TF-07 завершён локально/mock после независимого review без findings. Ручной login и явный preflight идут через CSRF POST, существующий worker и один SQLite slot с suite; credentials вводятся только в браузере цели. Readiness — last known результат с временем; новый worker после restart показывает `unknown` до явной проверки, recovery без replay. Целевой прогон: 100 passed, 2 skipped; полный unit: 716 passed, 60 известных split-layout fixture path failures, 3 skipped, новых отказов нет. Live и реальный браузер не запускались. Следующий отдельный этап — [TF-08, граница доступа для наблюдения](docs/superpowers/plans/2026-12-07-testforge-roadmap.md#tf-08--граница-доступа-для-наблюдения), начиная с синтетического fixture. [Результат и ограничения TF-07](HANDOFF.md#результат-tf-07). Ниже сохранена история предыдущих этапов.
- Владелец утвердил Ask-Toby первым пилотом, локальный запуск, отдельное согласование записи, экспорт WebSuite YAML и BYOK с DeepSeek плюс провайдером команды. Переносимость на сторонний продукт проверяем после пилота. Telegram остаётся отдельным направлением.
- В пилоте приоритетен положительный пользовательский сценарий. Проверки короткие и целевые, с минимальными проверками критичных отказов. Широкое покрытие отложено.
- [Спецификация](docs/superpowers/specs/2026-12-07-testforge-product-design.md) и [roadmap](docs/superpowers/plans/2026-12-07-testforge-roadmap.md) задают реализацию. TF-00 подтвердил локальную базу `master` на `f6c9116`: запускать из корня workspace с `PYTHONPATH=implementation/src`, брать Web-профиль и фикстуры из корня. CLI провалидировал демо из двух тестов, 29 целевых unit-тестов прошли. Chromium в песочнице пока не подтверждён. Следующий этап — TF-01 в отдельном чате. Проверки и состояние split layout записаны в [HANDOFF](HANDOFF.md).
- TF-02 завершён. `testforge ui` запускает локальный dashboard на `http://127.0.0.1:8766/` с extra `web-ui`. `create_app(data_dir)` сохраняет путь для реестра проектов. POST требует точный origin и поле формы `csrf_token`. Следующий этап отдельного чата — TF-03, реестр проектов. [Точка продолжения](HANDOFF.md#результат-tf-02)
- TF-03 завершён. Реестр сохраняет проект в `data_dir/testforge.sqlite3` со стабильным целочисленным ID, каноническим origin и отдельным стартовым путём. Для привязки в TF-04 использовать `parse_project_url` также на `WebProfile.base_url`. [Результаты и точка продолжения](HANDOFF.md#результат-tf-03)
- TF-04 завершён. SQLite хранит привязку проекта, набора и профиля по ID. `WebCatalog.resolve` повторно проверяет origin и возвращает точные YAML-байты либо ID фиксированного beta-набора. Демо проходит локальную привязку, просмотр и перезапуск. Следующий этап — TF-05 с подставным runner и тестом атомарного claim. [Проверки и интерфейс выбора](HANDOFF.md#результат-tf-04)
- Для этапов TestForge Sol руководит решениями и принимает результат; исполнители получают подходящую роль с `gpt-6-luna`, независимое ревью — `gpt-6.1-sol` с высоким усилием. Это маршрутизация проекта, не изменение общих правил пользователя.
- TF-05 завершён по карточке на офлайн-доказательстве: целевые тесты 225 passed, 2 skipped, exit 0; fake worker подтвердил claim/409, snapshot и SHA-256, terminal только после проверки полного отчёта, recovery без replay. Широкий unit дал 671 passed/60 failed/2 skipped; отказы остались в четырёх split-layout fixture-модулях (`test_judge.py`, `test_rubric.py`, `test_run_verifier.py`, `test_scenarios.py`). Штатный браузерный HTTP smoke ещё ожидался и не входил в ту приёмку. TF-06 выполнен локально; текущая точка продолжения записана следующей строкой. Детали и FS/SQLite caveat — в [HANDOFF](HANDOFF.md#результат-tf-05).
- TF-06 локально реализован. Долговечное решение: YAML exact repeat использует только bytes текущего `WebCatalog.resolve` при совпавшем SHA; raw YAML не архивируется. Beta repeat — current-only; исчезнувший test ID выбирается человеком заново, без auto-fallback. Full-suite и split-layout failures — открытые ограничения; TF-07 следующий этап при предусловиях mock login/preflight и актуального runbook. Детали записаны в [HANDOFF](HANDOFF.md#результат-tf-06).

## Веб-автотесты · 2026-12-02

- Рабочая ветка `codex/ask-toby-web-e2e`, репозиторий `implementation/`. На `54228aa` в рабочем дереве уже были изменения фиксированной проверки Ask-Toby beta. Перед работой сверить `git status` и сохранить эти правки.
- Владелец утвердил MVP через CLI и редактируемые YAML-наборы. Веб-интерфейс обсуждается отдельно. W4a генерирует ручной тест-кейс по промпту. W4b и W4c генерируют автотесты по промпту или готовому файлу с тест-кейсом через общий процесс на базе Playwright MCP.
- [План W0–W6](docs/superpowers/plans/2026-12-02-web-autotests.md) задаёт ограниченное исследование через Playwright MCP, проверку черновиков и запуск сохранённых наборов через Python Playwright. W0 завершён. Принятые схемы и ограничения находятся в [ADR-008](docs/adr/008-web-autotest-contracts.md).
- Ветка `codex/ask-toby-web-e2e`, база `54228aa`. Изменения beta по-прежнему незакоммичены. Для следующей сессии нужен тот же checkout; не переносить и не откатывать эти файлы. W1 завершён; W2 начинается только по отдельному запросу владельца.
- Базовая команда из checkout `python -B -m pytest -o pythonpath=src -p no:cacheprovider tests/unit/test_web_cli.py tests/unit/test_web_beta.py` прошла `19 passed in 0.55s` на Python 3.12.5 / pytest 8.3.3 с разрешённым loopback. `pythonpath=src` обязателен: без него импортируется другая копия пакета. В обычном sandbox второй тест CLI зависал на Windows socketpair; beta-изменения требуют отдельной приёмки.
- Python Playwright 1.47.0 и Chromium 1134 прошли отдельный loopback smoke с heading `W0 demo`, label `Search`, link `Next`. Python Playwright 1.47.0 ниже `pyproject.toml` требования `>=1.48`; использовать совместимую версию для W2.
- MCP stdio proof прошёл с Node v24.22.3, npm CLI 10.9.4, `@playwright/mcp` 0.0.86, Python `mcp` SDK 2.3.0 и Chromium 1134. `initialize`, `tools/list` (25), `browser_navigate`, `browser_snapshot` подтвердили loopback heading, textbox и link. Proof-файлы были во временной папке `%LOCALAPPDATA%\Temp\testforge-mcp-proof`. Python SDK `--target` требует добавить `pydeps\win32`, `win32\lib`, `pywin32_system32` в `sys.path` и DLL-папку через `os.add_dll_directory`. Запуск потребовал одобренной узкой loopback-эскалации. Платные LLM-вызовы и staging не использовались.
- Доступ Ask-Toby beta нужен только на W6. Для `e2e-reset` требуется явное разрешение по `AGENTS.md`.

## W4a handoff · 2026-12-02

- W4a implemented in the same uncommitted `implementation/` checkout. Preserve existing beta and W0–W3 changes. `testforge web case generate --prompt ... --out ... [--config <llm-only-yaml>]` generates an editable ManualCase v1 YAML draft. It reads only the LLM mapping, needs no Telegram config, uses Anthropic with SDK retries disabled, one provider attempt, output cap 2048 tokens and at most 90 seconds (lower configured timeout is preserved). It does not launch a browser or MCP.
- Prompt grounding removes unsupported preconditions and expected results and adds `needs_review`. Strict model validation rejects malformed drafts. Output is published atomically without clobbering an existing path, including a concurrent creator.
- Verified focused command (Python 3.12): `python -B -m pytest -o pythonpath=src -p no:cacheprovider tests/unit/test_web_case_cli.py tests/unit/test_web_suite_cli.py tests/unit/test_web_cli.py tests/unit/test_config.py tests/unit/test_providers.py tests/unit/test_web_beta.py` — **92 passed in 4.06s** with scoped loopback approval. Tests use provider/browser doubles; no real LLM, MCP or staging use. CLI exercise used a provider stub. Optional user invocation with preconfigured `TESTFORGE_LLM_API_KEY`: `python -B -m testforge.cli web case generate --prompt "На главной проверь форму поиска" --out cases/web/search.yml`; a valid draft may include `needs_review`.
- Next milestone W4b only after a separate owner request, in this same checkout. Do not start W4c or modify Ask-Toby.

## W1 handoff · 2026-12-02

- Реализация на ветке `codex/ask-toby-web-e2e` в текущем checkout. Demo profile: `config/web/profiles/demo.yml`; suite: `fixtures/web/suites/demo-search.yml`. Схемы и загрузчики: `src/testforge/web_suites/`; CLI: `web suite list/show/validate`.
- IPv6 regression: до исправления valid `http://[::1]:8765` давал `http://::1:8765` в `allowed_origins`; теперь brackets сохраняются в `base_url` и normalized origins.
- Точечная проверка `python -B -m pytest -o pythonpath=src -p no:cacheprovider tests/unit/test_web_suites.py tests/unit/test_web_suite_cli.py tests/unit/test_web_cli.py tests/unit/test_web_beta.py`: `37 passed in 1.05s`, разрешённый локальный прогон, browser/request fakes. `git diff --check` чистый; прямой demo load и `web --help` прошли.
- Единственный полный запуск `python -B -m pytest -o pythonpath=src -p no:cacheprovider tests` имел loopback approval, собрал 557 тестов, но остановлен по лимиту 55 секунд в `tests/integration/test_plan_scenarios.py`; полного результата нет. Более ранний sandbox-only `tests/unit` остановился на `tests/unit/test_judge.py`.
- Ruff и mypy не установлены (`No module named ruff` / `No module named mypy`); зависимости не ставились. Следующий шаг — W2 только по отдельному поручению владельца, в этой же ветке и checkout. Сохранить beta и W1 изменения.
## W2 handoff · 2026-12-02

- W2 is implemented on uncommitted branch `codex/ask-toby-web-e2e` in checkout `implementation/`. Preserve beta/W0/W1 and W2 changes. Next milestone is W3, only on a separate owner request.
- Runner: `src/testforge/web_suites/runner.py`; v1 report writer: `results.py`; CLI: `testforge web run --profile demo --suite fixtures/web/suites/demo-search.yml [--test search-is-visible]`. Suite is validated before browser startup. Selected tests run sequentially in fresh contexts. `runs/web/<run-id>/suite-result.json` is atomic and hashes the exact validated suite bytes. Beta `result.json` and Telegram reports remain compatible.
- `RunStore.create_run` creates/verifies the root before retrying only child `mkdir()` name collisions. Eight simultaneous allocations passed. A bounded regression confirms a regular-file root raises promptly.
- Focused W2 + W1/beta + RunStore command: `python -B -m pytest -o pythonpath=src -p no:cacheprovider tests/unit/test_web_suite_cli.py tests/unit/test_web_suites.py tests/unit/test_web_runner.py tests/unit/test_run_store.py tests/unit/test_web_cli.py tests/unit/test_web_beta.py` — **63 passed in 2.27s**. Chromium integration: redirect + bad assertion/continue **2 passed in 6.84s**; timeout/continue **1 passed in 4.99s**. Denied redirect destination received zero requests. Full CLI suite passed 2 tests; `--test search-is-visible` passed exactly 1; empty isolated browser directory returned blocked/exit 2 and printed setup guidance.
- Runtime proof used Python Playwright 1.48.0 + Chromium 1140 in `%LOCALAPPDATA%\Temp\testforge-w2-*`; global Python was unchanged. For reproduction from `implementation/` with Python 3.12: `python -m venv .venv`; `.\.venv\Scripts\Activate.ps1`; `python -m pip install -e . "playwright==1.48.0"`; `python -m playwright install chromium`. In terminal 1 run `python -m http.server 8765 --bind 127.0.0.1 --directory fixtures/web/demo`; in terminal 2 run `python -m testforge.cli web run --profile demo --suite fixtures/web/suites/demo-search.yml` (append `--test search-is-visible` for one case).
- CDP Fetch proves each navigation redirect hop is stopped before a forbidden destination receives a request; resource origins are checked separately. This covers Chromium intercepted requests, not OS-level outbound networking. No live Ask-Toby, LLM or MCP used. `git diff --check` and `compileall` passed. Ruff/mypy were not installed or run.

## W3 handoff · 2026-12-02

- W3 observer is `src/testforge/web_suites/mcp_observer.py`. It supports only literal loopback HTTP origins with exact allowed document paths. HTTPS and external profiles fail before MCP starts. It invokes only `browser_navigate` and `browser_snapshot` from MCP core.
- Snapshot projection keeps bounded role/name and allowlisted internal link path. It drops MCP refs, field values, cookies and link query strings. Serialized observation has an 8 KiB UTF-8 cap. MCP pin is `@playwright/mcp` 0.0.86 and Python SDK pin is `mcp==2.3.0`, exposed through `python -m pip install -e ".[web-mcp]"`.
- Reuse `%LOCALAPPDATA%\Temp\testforge-mcp-proof` and official npm CLI 10.9.4 from W0. Set `TESTFORGE_PLAYWRIGHT_MCP_CLI` to `node_modules\@playwright\mcp\cli.js`; `TESTFORGE_NODE` is optional if `node.exe` is on PATH. Set `TESTFORGE_CHROMIUM_PATH` to an installed Chromium. `C:\Users\paradise\AppData\Local\ms-playwright\chromium-1255\chrome-win64\chrome.exe` worked with the pinned MCP in the local proof.
- From `implementation/`, run the real local integration with `python -B -m pytest -o pythonpath=src -p no:cacheprovider tests/integration/test_mcp_observer.py`. It creates loopback-only demo, same-origin forbidden redirect and denied-origin popup targets on ephemeral ports. Focused offline checks use `python -B -m pytest -o pythonpath=src -p no:cacheprovider tests/unit/test_mcp_observer.py`.
- Real integration `python -B -m pytest -vv -s -o pythonpath=src -p no:cacheprovider tests/integration/test_mcp_observer.py` passed `1 passed in 6.26s` with `@playwright/mcp` 0.0.86, SDK 2.3.0 and Chromium 1255. The combined W3 plus focused W1/W2 command covering `tests/unit/test_mcp_observer.py tests/integration/test_mcp_observer.py tests/unit/test_web_suites.py tests/unit/test_web_runner.py tests/integration/test_web_runner_browser.py tests/unit/test_web_suite_cli.py` passed `34 passed in 15.06s`.
- Real snapshot returned heading `TestForge web demo`, `searchbox` `Search`, and `Local next` normalized to `/popup`. Same-origin redirect to forbidden `/not-allowed` and popup to another loopback port both produced zero destination hits. Test binds only loopback and ephemeral ports. No staging or LLM calls.
- Normal setup is `python -m pip install -e ".[web-mcp]"`; when reusing W0 `pip --target` SDK, set `TESTFORGE_MCP_SDK_PATH` to `%LOCALAPPDATA%\Temp\testforge-mcp-proof\pydeps`. Set `TESTFORGE_PLAYWRIGHT_MCP_CLI`, `TESTFORGE_NODE` and `TESTFORGE_CHROMIUM_PATH` as documented in the W3 plan. The exact MCP 0.0.86 and SDK 2.3.0 versions are checked before the process starts.
- Next milestone is W4a only on a separate owner request. Preserve beta, W1, W2 and W3 changes.

## W4a DeepSeek switch · 2026-12-02

- Owner decision: W4a web case generation defaults to DeepSeek with fixed `https://api.deepseek.com`, model `deepseek-flash`, JSON output, thinking disabled and SDK retries off. It reads only `TESTFORGE_DEEPSEEK_API_KEY` (or an LLM-only config referencing that variable); it does not fall back to `TESTFORGE_LLM_API_KEY`. Anthropic/OpenAI remain available to other TestForge flows. See ADR-008 and the W4a correction in `docs/superpowers/plans/2026-12-02-web-autotests.md`.
- Targeted provider/config/CLI suite reported by implementer: `97 passed in 4.57s` across six unit files. Provider wire tests use stubs; no real DeepSeek call. `git diff --check` passed. This does not establish live API compatibility or generation quality.
- Cost remains unknown: adapter returns `cost_usd: 0.0` with `metadata.cost_status: unknown`; W4a does not persist spend. Do not treat zero as measured cost in future reporting.
- Next milestone W4b remains unstarted and requires a separate owner request. Preserve all existing changes in the current `codex/ask-toby-web-e2e` checkout.

## W4a draft diagnostic correction · 2026-12-02

- The safe parser diagnostics and a concrete ManualCase v1 JSON example were added to the W4a prompt/parser. The example is explicitly marked as shape-only; validation remains strict, output remains no-clobber, and generation makes one provider request with no retry. Prompt validation and output checks use stubs; no live DeepSeek response was inspected, so the cause of the earlier live draft failure remains unknown. Reported scoped offline checks: initial red run 6 failed/21 passed, then W4a-focused green 27 passed in 3.00s; a separate provider regression check was still running at handoff. W4b still requires a separate owner request.

## Режимы генерации · 2026-12-02

- План предусматривает два явных пути выбора. CLI использует DeepSeek API. Поручение в текущем чате Codex использует ограниченные наблюдения W3 и общие контракты `ManualCase`/`WebSuite`, без DeepSeek. Запуск в чате происходит только если он включён в поручение и использует общий W2 `web run`; результат — `suite-result.json`.
- W4d добавлен после W4b и W4c, W5 теперь принимает оба режима. W4b остаётся следующим отдельным этапом. W3 поддерживает только loopback; staging остаётся в W6. Автоматический локальный `codex exec` — возможная отдельная работа после проверки авторизации, разрешений и структурированного ввода-вывода.
- Изменён план `docs/superpowers/plans/2026-12-02-web-autotests.md`. Проверка в этой сессии должна ограничиться ссылками и diff; milestones не реализовывать.

## Поворот к beta smoke · 2026-12-02

- Продолжать в незакоммиченном checkout `implementation/`, ветка `codex/ask-toby-web-e2e`. Существующие изменения сохранять.
- Приоритет здесь — фиксированный Web beta smoke W6a/W6b. Живой Telegram E2E идёт в параллельном чате; его статус и результаты здесь не предполагать и работу не дублировать. Перед staging окном согласовать доступность и отсутствие конфликтующих записей.
- W1/W2 дают локальную схему и runner на demo. W3 проверен только на loopback. `WebSuite` не покрывает авторизованную загрузку и асинхронный ответ чата. Владелец подтвердил ранее успешный live-вызов DeepSeek и сохранённый YAML `ManualCase`; W4a завершён и необязателен. W4b/W4c/W4d и генерационно-ориентированная W5 отложены до доказанной потребности после live E2E.
- Текущие три фиксированных beta-артефакта `runs/web/run-20261201-153356/result.json`, `runs/web/run-20261201-161838/result.json` и `runs/web/run-20261201-161901/result.json` имеют статус `blocked`, оба кода `missing_session_cookie` и `missing_expected_account_id`. Это не успешное staging evidence и не доказательство состояния всех возможных прогонов.
- Следующий шаг — только W6a после отдельного явного поручения. Сверить checkout, ожидаемый ID синтетического слота A, валидную локально предоставленную сессию через утверждённый secret path и окно без конфликтующих записей. Секреты `E2E_SESSION_COOKIE` и `E2E_EXPECTED_ACCOUNT_ID` не выводить и не сохранять. `testforge web --target beta --preflight` выполнять один раз только после отдельного разрешения; это read-only проверка активной сессии и совпадения ID. При блокировке записать точную недостающую предпосылку. `e2e-reset` в W6a не выполнять.
- W6b начинается после успешного preflight и согласованного окна записи. Выполнить flow upload synthetic PDF → review → чат ALT/disclaimer дважды независимо, каждый раз в отдельном браузерном запуске с повторной проверкой действующей сессии профиля. Приёмка требует два успешных результата. Reset и подтверждение очистки в W6b не входят.
- Два принятых W6b запуска станут первоначальной повторяемой staging-базой фиксированного Web smoke. Это отдельно от будущей пострелизной регрессии. После принятых Telegram/Web баз предложить минимальный набор подтверждённых критических flow, затем отдельно согласовать target и trigger пострелизных проверок. Автоматизацию, расписание и deploy hook не включать без решения владельца.
- Реальных staging-вызовов в текущей работе не было. Следующая сессия не должна запускать preflight без отдельного поручения.

## W6a профиль · 2026-12-03

- Владелец выбрал выделенный локальный профиль `%LOCALAPPDATA%\TestForge\profiles\ask-toby-beta` для первого ручного входа в headed Chromium и повторного запуска CLI. Для W6a не переносить cookie вручную. `web --target beta --login` и `web --target beta --preflight --use-profile` требуют заранее подтверждённый ID синтетического слота A в `E2E_EXPECTED_ACCOUNT_ID`; профильный запуск проверяет активную сессию и ID.
- Это решение заменяет прежнюю подготовку W6a через `E2E_SESSION_COOKIE` в записи выше. Полный CLI smoke доступен с cookie; Playwright MCP может использовать авторизованный профиль.
- Запускать команды из `implementation/` через `python -B -m testforge.cli` с `PYTHONPATH` на локальный `src`, так как глобальный entrypoint указывал на другой checkout. ID задавать локально без его включения в команды или заметки.
- W6b остаётся отдельным полным smoke. Reset и чистый аккаунт отложены до будущего сценария, отдельное разрешение потребуется для каждого запуска reset. W6a live profile reuse и preflight подтверждены отчётами ниже.
- Локальные проверки прошли: focused CI-free unit suite — 58 passed; полный локальный suite — 609 passed, 1 skipped. Первая попытка в отдельном видимом Chromium «Вход — ask-toby» завершилась с `LOGIN_TIMEOUT` в `runs/web/run-20261203-095342/result.json`; она не подтвердила повторное использование профиля. Причину таймаута не предполагать.
- После ручного входа владельца последующие live evidence подтвердили создание профиля и его повторное использование: `runs/web/run-20261203-100055/result.json` — `web_login`/session `passed` (43 468 ms); `runs/web/run-20261203-100201/result.json` — отдельный `web_preflight`/session `passed` (1 468 ms). W6a успешно завершён. W6b остаётся отдельным поручением и требует согласованного окна. Reset отложен и не входит в smoke.

## W6b preliminary MCP pass · 2026-12-03

- `runs/web/run-20261203-131447/result.json` и `agent-actions.jsonl` фиксируют один успешный предварительный живой MCP flow под `hold_test_account`. Web-сессия прошла с ранее ожидаемым ID; его принадлежность служебным слотам A/B не проверялась. Все шесть шагов passed; analysis занял 25.485 s, общий journal run — 39.5 s. Synthetic PDF принят, review открылся, chat POST accepted/reply completed, ALT 25 и disclaimer true. Сброс не выполнялся.
- Перед upload в этом запуске Telegram chat был inactive, список документов пуст и открытой подборки не было. Это сигналы состояния на момент проверки, не доказательство общей координации или чистоты всех слотов.
- `run-20261203-131404` остановился без записи с `MCP_TOOLS_UNSUPPORTED` из-за устаревшего имени инструмента; успешный запуск использовал `browser_run_code_unsafe`.
- W6b не принят целиком. Впереди два независимых успешных прохода, каждый с повторной проверкой действующей сессии профиля. Проба не подтверждает глобальное состояние слотов.

## W6b account and reset clarification · 2026-12-03

- По [upstream-регламенту staging](https://github.com/LedenevS/ask-toby/blob/refactor/ops/staging.md#тестовый-вход-для-e2e-ask-130) служебные слоты A/B определяются синтетическими маркерами и `source=e2e`; они отличаются от вручную авторизованной Telegram-учётной записи в пробе `run-20261203-131447`. В пробе прошёл ранее ожидаемый ID, принадлежность к A/B не подтверждена. Не называть её запуском слота A.
- Reset слотов A/B нельзя считать очисткой пробного запуска без отдельной проверки соответствия. На момент этой записи обсуждался доступ оператора. Последнее решение владельца отменило прежнее разрешение на reset и отложило этот сценарий.

## W6b handoff update · 2026-12-03

- Это обновление заменяет прежний порядок W6b с обязательным reset и подтверждённой очисткой. Пользователь отменил требование reset; прежнее разрешение больше не действует. Reset и сценарий чистого аккаунта отложены, каждый будущий запуск reset требует отдельного явного разрешения.
- Ближайший путь — Playwright MCP с авторизованным профилем в согласованное окно. Каждый повтор запускается в новом браузерном запуске с повторной проверкой действующей сессии, без требования новой авторизации или отдельного cookie. Блокировка аккаунта действует между процессами и checkout на одном компьютере для одного пользователя ОС.
- Полный исходный TestForge CLI остаётся вариантом через локальный `E2E_SESSION_COOKIE`. `--login` создаёт профиль, `--preflight --use-profile` проверяет сессию, полный smoke из профиля пока не поддержан. Операторский SSH не блокирует browser flow.
- Служебные слоты A/B не смешивать с ручным браузерным аккаунтом. Принадлежность аккаунта пробы `run-20261203-131447` к A/B не подтверждена. Сохраняются два независимых успешных прохода, проверка фоновой обработки и запрет автоматического повтора после неоднозначной записи. Проверять связь загрузки, нового review и нового ответа с текущим документом. Для проверки источника ответа использовать различимую дату/значение синтетической фикстуры и вопрос о нём; прежний ALT 25 недостаточен. Проба остаётся предварительным свидетельством.

## W6b run A · 2026-12-03

- Ветка `codex/ask-toby-web-e2e`. Read-only preflight прошёл в `runs/web/run-20261203-154219/result.json`. Предварительный MCP run `runs/web/run-20261203-131447` проверял старую синтетическую фикстуру ALT 25; это отдельный результат.
- PDF A `runs/w6b-fixtures/w6b_repeat_a_2026-11-23_alt29.pdf` содержит дату 23.11.2026 и ALT 29. Его запустил временный `runs/w6b_browser_repeats.py --alt-a 29` через MCP под блокировкой аккаунта, не штатный CLI с фиксированным ALT 25.
- Артефакты запуска: `runs/web/run-20261203-155607/result.json` и `agent-actions.jsonl`. Этапы MCP, session, upload, analysis и review прошли. Chat reply завершился, затем проверка сообщила `ALT_ANSWER_INVALID`. Причина пока неизвестна; отдельное чтение чата её уточнит. Не делать вывод о причине по ожиданию штатного CLI.
- В `runs/web/run-20261203-160128/result.json` read-only проверка в новой MCP-сессии нашла точный вопрос от 23.11.2026. Ответ этого хода содержал ALT 29 и дисклеймер, дату ответа не повторил. Это не меняет исходный failed статус A. Источник ошибочного выбора или тайминга теста ещё исправляют; точная причина в DOM не установлена.
- PDF B `runs/w6b-fixtures/w6b_repeat_b_2026-11-27_alt37.pdf` содержит дату 27.11.2026 и ALT 37. На момент этой записи он был подготовлен, но не запускался, поэтому W6b оставался открытым. Reset не выполнялся. Итог повторов записан ниже.

## W6b live business checks A and B · 2026-12-03

- Подтверждены два полных живых beta flow в отдельных браузерных запусках с сохранённым профилем, без reset. W6b подтверждён по бизнес-проверкам с оговоркой по автоматическому отчёту A. Ответ A подтверждён отдельным чтением истории, исправленная автоматическая проверка прошла в B.
- A использовал временный gitignored harness `runs/w6b_browser_repeats.py --alt-a 29` и PDF `runs/w6b-fixtures/w6b_repeat_a_2026-11-23_alt29.pdf` с датой 23.11.2026 и ALT 29. Исходный `runs/web/run-20261203-155607/result.json` остаётся failed, exit 1, `ALT_ANSWER_INVALID`. В `runs/web/run-20261203-160128/result.json` отдельная read-only MCP-проверка подтвердила соответствующий вопрос и ответ с ALT 29 и дисклеймером. Не выводить точную причину сбоя A.
- B повторён через harness с `--only-b`, использовал PDF `runs/w6b-fixtures/w6b_repeat_b_2026-11-27_alt37.pdf` с датой 27.11.2026 и ALT 37. `runs/web/run-20261203-160338/result.json` и `agent-actions.jsonl` завершились passed, exit 0 за 44 266 ms; ALT 37 и disclaimer true, reset=false, ambiguous=false.
- Следующая отдельная работа — автоматическая повторяемость штатного CLI с профилем и W7. Служебные ID не сравнивались.

## Saved-profile CLI smoke handoff · 2026-12-03

- Local CLI now supports full beta smoke from the existing profile: from `implementation`, run `python -B -m testforge.cli web --target beta --use-profile`. Profile is `%LOCALAPPDATA%\TestForge\profiles\ask-toby-beta`; set `E2E_EXPECTED_ACCOUNT_ID` locally. CLI validates session/account, then acquires the per-account lock for this OS user on this computer. Read-only preflight remains `--preflight --use-profile`; use `--login` for expired/missing profile recovery.
- Smoke uses synthetic `fixtures/documents/lab_report_001_biochem_normal.pdf` (15.10.2026), expected ALT 25 and disclaimer. Report: `runs/web/<run>/result.json`. No automatic retry after writes; no reset.
- Implementer reported 57 Web tests passed; the live CLI milestone is now verified below. Telegram work is deferred; W7 remains separate.

## First authorized saved-profile CLI attempt · 2026-12-03 17:34 Minsk

- `runs/web/run-20261203-173448/result.json` ended `blocked` with `missing_expected_account_id`. The journal contains only run-begun and blocked events. The attempt stopped before opening a browser or making beta requests, uploads, or chat messages; no beta writes occurred.
- At the time of this blocked attempt, the Process/User environment and local `.env` lacked canonical `E2E_EXPECTED_ACCOUNT_ID`. Configuration was subsequently recovered from the matching successful W6a CLI setup and set in the gitignored repo `.env`; do not read or print the value.

## Saved-profile CLI live milestone · 2026-12-03

- One authorized full smoke passed in the agreed beta window: `runs/web/run-20261203-174516/result.json` and `agent-actions.jsonl`; schema v1, overall `passed`, native exit 0. Timings: session 1 405 ms, upload 37 062 ms, review 125 ms, chat 7 906 ms.
- The run used one synthetic `lab_report_001_biochem_normal.pdf` and one question; ALT 25 and disclaimer checks passed. No reset. The CLI received `E2E_EXPECTED_ACCOUNT_ID` through process environment, sourced privately from gitignored `implementation/.env`; the value is not recorded here.
- This verifies the live CLI milestone; repeatability across two CLI runs was not checked. The earlier `run-20261203-173448` remains blocked before beta requests or writes. 57 local Web tests passed. Telegram is deferred; W7 remains separate.

## Web W7 · 2026-12-04

- W7 принят. Владелец утвердил один штатный Web smoke и два новых последовательных прогона CLI с сохранённым профилем. Использован выделенный Windows-профиль TestForge с проверкой ожидаемого аккаунта перед записью. В песочнице `LOCALAPPDATA` указывает на другой каталог, поэтому требовался разрешённый доступ к штатному профилю и beta.
- `python -B -m testforge.cli web --target beta --use-profile` завершился с exit 0 в обоих прогонах. Отчёты и журналы в `runs/web/run-20261204-102001/` и `runs/web/run-20261204-102117/`. Проверены четыре фазы, ALT 25 и дисклеймер. Отдельные запуски Chromium не пересекались. Использовалась одинаковая синтетическая фикстура. Серия подтверждает повторяемость команды, а источник данных из конкретной копии PDF остаётся неподтверждённым. Reset не выполнялся.
- Локально 57 тестов прошли за 5.63 с с разрешённым Windows loopback для asyncio. Команда и границы проверки в [HANDOFF.md](HANDOFF.md) и [Web-плане](docs/superpowers/plans/2026-12-02-web-autotests.md#w7--критичный-web-beta-smoke).
- Ветка `codex/ask-toby-web-e2e`, HEAD `6b7936d`. W7 изменил документацию и создал два ignored live-отчёта с журналами. Коммита и публикации не было. W8 отдельно утверждён как ручной smoke на beta после подтверждённой выкладки; детали и текущие блокеры записаны ниже. Telegram отложен.

## W8 handoff · 2026-12-04

- В существующем checkout `implementation/` подтверждены ветка `codex/ask-toby-web-e2e`, HEAD и локальный `origin/master` `6b7936d902e2f5302a505011ae16aabd3eab4ffe`; удалённая ветка в W8 не сверялась. W7 отчёты `102001` и `102117` прочитаны: schema v1, overall passed, все четыре фазы прошли, журналы на месте. W7 повторно не запускался.
- Владелец утвердил ручной W8 на beta после подтверждённого деплоя Ask-Toby; приложение развёртывается на другом хосте. Окно и выделенный аккаунт были свободны на момент проверки; при возобновлении позже проверить их доступность заново. GitHub deployments показывает Vercel Preview/Production, без beta confirmation; `staging.md` документирует web и API отдельно на VPS. Beta health endpoint вернул `status: ok`, версии нет. GitHub-коннектор к репозиторию вернул 404. Сведений о конкретной выкладке пока нет, ожидается ответ владельца Ask-Toby; его подтверждение со временем/записью достаточно, SHA — при наличии. Локально подтверждены профиль, синтетическая фикстура и настройка ожидаемого аккаунта; значение не раскрывать. W8 smoke не начинался. Первый предложенный прогон: штатный CLI на текущем Windows-хосте с существующим профилем, сохранить exit code, `result.json` и `agent-actions.jsonl`, привязав к деплою. Один прогон — предложение для первого smoke, не постоянное число на релизы. Автоматизация и запуск на хосте деплоя не утверждены. W7 не является результатом W8.

## Расширение Web E2E · 2026-12-04

- Владелец поручил реализовать пункты «Документы и показатели» и «Web-регрессия». Новые команды `web --target beta --use-profile --suite documents-markers` и `web --target beta --use-profile --suite web-regression` описаны в [плане](docs/superpowers/plans/2026-12-04-ask-toby-web-suites.md) и [runbook](docs/ASK_TOBY_WEB_BETA.md#сьюты-документов-показателей-и-web-регрессии).
- Сьют документов связывает идентификатор новой загрузки с подборкой, архивом и видимой историей АЛТ 58 от 05.11.2026. Сьют Web-регрессии проверяет историю, переключение на синтетического близкого и обратно, анкету и память без сохранения правок. Контракты сверены с исходниками Ask-Toby в `refactor`. Живую совместимость проверить на beta. W8 остаётся отдельной проверкой.
- Владелец задал порядок отдельных промптов: `E2E-01` планирование, `E2E-02` сверка существующего черновика и правка плана, `E2E-03` реализация. Для продолжения использовать [новый план](docs/superpowers/plans/2026-12-04-ask-toby-web-e2e-plan.md) и точку продолжения в `HANDOFF.md`. В сессии планирования код и тесты остались в рабочем дереве, свежего прогона не было.

## E2E-02 сверка · 2026-12-04

- Сверка завершена. Ветка `codex/ask-toby-web-e2e`; HEAD и локальный `origin/master` `6b7936d902e2f5302a505011ae16aabd3eab4ffe`; Ask-Toby refactor `4a21ef80e46b9afaed30efd27406bb935222750b`.
- CLI help показал `--suite`. Целевой набор pytest: exit 1, 92 passed, 4 failed в regression unit doubles. Beta live и Chromium не запускались.
- E2E-03: исправить doubles/тесты R1–R3, проверить D1–D3 gaps и I1 журнал фаз/статусы по плану. Сохранить account guard/lock, schema v1, W7. Live запись требует синтетических данных и согласованного окна.

## E2E-03 локальная реализация · 2026-12-04

- Реализованы D1–D3, R1–R3, I1–I2 в текущем незакоммиченном checkout на HEAD `6b7936d902e2f5302a505011ae16aabd3eab4ffe`. Подробности и следующий шаг — в `HANDOFF.md`.
- Финальный целевой набор из шести unit-файлов и трёх browser-модулей: 117 passed за 18.41 с (111 unit и 6 browser), exit 0. `web --help` показал `--suite`; `git diff --check` прошёл. Подробности и различие между финальным целевым набором и полным прогоном см. в `HANDOFF.md`.
- D1 сверяет batch ID до перехода, затем ждёт exact `Резюме`; D2/D3 связывают архив, review, ALT, дату и document ID. R2 проходит возврат к «Я»; R1/R3 покрывают ошибки, загрузку и отмену без записи. I1 сохраняет schema v1 и phase-scoped journal IDs; I2 сохраняет W7.
- Полный локальный прогон: 728 passed, 1 skipped за 211.07 с, exit 0; он использовал предыдущий интегрированный снимок. Необязательный MCP observer пропущен по условию проекта, так как `TESTFORGE_PLAYWRIGHT_MCP_CLI` не задан.
- Live suites на beta не запускались. Для живой приёмки нужно отдельно согласовать окно записи и подтвердить выделенный синтетический аккаунт и подготовленного синтетического близкого. W8 остаётся отдельной задачей после подтверждения выкладки.

## E2E-03 на beta · 2026-12-04

- Сохранённая сессия действовала. `web-regression` прошёл полностью (`run-20261204-153344`).
- `documents-markers` прошёл до фазы `markers` и остановился на неоднозначном локаторе трёх списков показателей (`run-20261204-153401`, `MARKERS_FAILED`). После исправления проверка АЛТ 58, даты и ссылки на документ прошла на уже загруженном PDF. Для единого зелёного отчёта нужен полный прогон с новой загрузкой в согласованное окно. [Результаты](HANDOFF.md#приёмка-e2e-03-на-beta--2026-12-04)

## TestForge Web UI — передача · 2026-12-04

- Утверждён только план: [шесть этапов Web UI](docs/superpowers/plans/2026-12-04-testforge-web-ui.md). Код интерфейса не реализован; текущая сессия не запускала тесты, браузер или Ask-Toby live. Предыдущая проверка плана была только `git diff --check` для документа.
- Объём: dashboard; продукты по HTTP(S) URL; привязка совместимых suite/profile; просмотр suites/tests; запуск полного набора либо отдельного YAML test; статус, длительности и безопасный journal; история и ручной повтор; AI-настройки provider/model/API URL как заглушка без credential storage и вызовов.
- Решение: локальный FastAPI/Jinja, SQLite, один Uvicorn worker и один сериализованный worker; общий синхронный execution entry для UI и CLI. Beta fixed suites W7, `documents-markers`, `web-regression` запускаются только целиком; YAML-suite допускает выбор `test_id`. Generic артефакт `suite-result.json`, beta `result.json`. AI не участвует в run.
- Начинать только по отдельному запросу и только с этапа 1: `testforge ui` на loopback, пустой dashboard, CLI parity и offline TestClient gate; live/browser Ask-Toby не нужен.
- Локальная сверка 2026-12-04: branch `codex/ask-toby-web-e2e`; HEAD и локальный `origin/master` — `6b7936d902e2f5302a505011ae16aabd3eab4ffe`; удалённую ветку не опрашивали. Рабочее дерево содержит чужие незакоммиченные и untracked изменения: сначала `git status --short --branch` из `implementation/`, затем сохранить всё без reset/clean/revert.
- Историческая beta-приёмка: W7 имеет два успешных последовательных прогона; E2E-03 `web-regression` прошёл, первый полный `documents-markers` остался failed (`MARKERS_FAILED`), отдельная read-only проверка исправленной фазы не меняет полный отчёт. W8 остаётся отдельно pending подтверждения deployment. Reset не выполнялся. Новая запись Ask-Toby — только на синтетическом аккаунте и в заново согласованное окно. Подробности и артефакты — в beta-секциях `HANDOFF.md`.
