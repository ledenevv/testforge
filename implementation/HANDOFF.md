# TestForge — передача следующей сессии

Дата: 2026-12-04, Europe/Minsk. Проект: `testforge`, версия `0.1.0`, рабочий checkout `implementation/`.
Репозиторий: [ledenevv/testforge](https://github.com/ledenevv/testforge). Этот документ передаёт состояние; он не разрешает следующий milestone или live-запуск.

## Текущая точка продолжения: Web UI · 2026-12-04

Web UI согласован отдельным планом, ещё не реализован. Начать можно только по отдельному поручению; первый шаг — этап 1 из [плана](docs/superpowers/plans/2026-12-04-testforge-web-ui.md): loopback `testforge ui`, пустой FastAPI/Jinja dashboard и offline CLI parity/TestClient gate. Вся продолженная спецификация ниже; актуальный Web UI handoff — в конце этого файла. Существующие незакоммиченные изменения сохранить.

**E2E-03 реализован.** `web-regression` прошёл на beta. Первый полный запуск `documents-markers` остановился на проверке показателей. [Результаты beta](#приёмка-e2e-03-на-beta--2026-12-04)

## Назначение, стек и структура

TestForge — внешний инструмент E2E-проверок Ask-Toby через публичные Telegram/Web-интерфейсы. Ask-Toby не изменяем.
Принятый Web MVP — CLI и редактируемые YAML. Пользовательский веб-интерфейс, расписания и deploy hooks не реализуются без отдельного решения.

- Python `>=3.12`, Typer `>=0.12`, Pydantic `>=2.10`, pydantic-settings `>=2.7`, PyYAML `>=6.0`.
- HTTPX `>=0.28`, Jinja2 `>=3.1`, structlog `>=24.4`; прямые SDK Anthropic `>=0.39` и OpenAI `>=1.60`.
- Telegram: Telethon `>=1.45,<2`; проверки: pytest `>=8.3`, pytest-asyncio `>=0.24`.
- Extra `web`: Playwright `>=1.48`; extra `web-mcp`: Python SDK `mcp==2.3.0`. MCP observer использует pin `@playwright/mcp` `0.0.86`.
- Extra `dev`: pytest-cov, Ruff, mypy и types-pyyaml. Точные объявления — [pyproject.toml](pyproject.toml).
- `src/testforge/cli.py`, `web_cli.py`, `web_beta.py` — CLI и фиксированный beta smoke; `web_suites/` — YAML, runner, ManualCase, MCP observer.
- `executor/`, `telegram/`, `scenarios/`, `validation/`, `verifier/`, `judge/`, `baseline/` — Telegram-исполнение, проверки и сравнение результатов.
- `providers/`, `reporting/`, `account_lock.py` — модели, отчёты/журнал и блокировка аккаунта.
- `config/`, `cases/`, `fixtures/`, `tests/unit/`, `tests/integration/`, `docs/`, `_bmad-output/` — настройки, примеры, тесты и решения.

Установка при необходимости: `python -m pip install -e '.[dev,web,web-mcp]'`, затем `python -m playwright install chromium`.
Не переустанавливать рабочее окружение автоматически. MCP-настройка — отдельная предпосылка, а не условие обычного сохранённого CLI smoke.
Все Python-команды выполнять из `implementation/`, используя текущий `src`; иначе может импортироваться другая копия пакета.

## Правила работы и расхода токенов

Сначала читать [AGENTS.md](AGENTS.md), применимые вышестоящие инструкции и актуальную часть [MEMORY.md](MEMORY.md). Одна сессия — один отдельно назначенный milestone.
Ничего не удалять без явного разрешения: файлы, данные, ветки, заметки и существующие изменения сохранять. Секреты и приватные данные в документы не переносить.
`LedenevS/ask-toby` — только чтение кода, документации и истории; все правки делать в TestForge, без PR/issues/comments в Ask-Toby.
Начинать с `using-superpowers`; для нового поведения применять brainstorming/planning, для дефекта systematic-debugging, перед заявлением о результате verification-before-completion.
Сначала проверять успех и отказ на mock/синтетических данных. Различать локальный результат и staging evidence; не считать невыполненную проверку пройденной.

- **Sol** принимает решения: анализ задачи, архитектура, разбиение работы и проверка интеграции. Рутинный код поручать Luna.
- **Luna (`gpt-6-luna`)** — исполнитель по умолчанию для кода, тестов, чтения файлов, узкого поиска, документации и рутинной отладки; обычно low/medium reasoning.
- Выбирать подходящую установленную роль VoltAgent; закреплённую TOML-модель явно переопределять на `gpt-6-luna`, если инструмент позволяет. Иначе выбирать совместимый профиль, не отдавать рутинный код Sol.
- `gpt-6.1-terra` подходит для скриншотов/UI; текстовые задачи распределять между Sol/Luna по правилам выше.
- Делегировать по запросу, для независимой проверки или заметно полезных параллельных частей. Простые связанные шаги выполнять одним агентом.
- Передавать минимум нужного контекста, точную цель и непересекающиеся файлы; запретить удаления. Для уточнений использовать того же агента, результат проверять перед интеграцией.
- Экономить токены: `rg`, точечные диапазоны, пакетное чтение независимых файлов, короткие отчёты с путями и доказательствами. Не дублировать исследование и полные логи.
- В чате по умолчанию caveman на языке пользователя. Итоговые сводки, handoff и другие сохраняемые документы писать обычным языком.

## Git и опубликованные изменения

Перепроверено 2026-12-04: текущая ветка `codex/ask-toby-web-e2e`; HEAD и локальный `origin/master` — `6b7936d902e2f5302a505011ae16aabd3eab4ffe`.
[Коммит `6b7936d`](https://github.com/ledenevv/testforge/commit/6b7936d902e2f5302a505011ae16aabd3eab4ffe): `feat: add Ask-Toby Web E2E tooling`.
Родитель — `54228aa5435bd9b1540f92f8333f56a8ea80232a`. Один новый коммит опубликован обычным push в `master`; родительская сессия дополнительно сверила GitHub master 2026-12-04.
Локальная ветка `master` осталась на `54228aa`; это не текущая ветка. Не переключать её и не считать обновлённой автоматически.
В коммите **47 файлов: 33 добавлены, 14 изменены, удалений нет; +7042/−50 строк**. Полный точный список: `git show --format= --name-status 6b7936d`.

- Изменены: `.env.example`, `README.md`, `pyproject.toml`, `src/testforge/cli.py`, `src/testforge/config.py`.
- Изменены: `src/testforge/executor/scenario_executor.py`, `src/testforge/providers/__init__.py`, `src/testforge/providers/anthropic.py`, `src/testforge/reporting/run_store.py`, `src/testforge/telegram/user_bot.py`.
- Изменены: `tests/integration/test_executor.py`, `tests/unit/test_providers.py`, `tests/unit/test_run_store.py`, `tests/unit/test_user_bot.py`.
- Добавлены: `MEMORY.md`, `cases/web/search.yml`, `config/web/profiles/demo.yml`, `fixtures/web/demo/index.html`, `fixtures/web/suites/demo-search.yml`.
- Добавлены: `docs/ASK_TOBY_WEB_BETA.md`, `docs/ASK_TOBY_WEB_MAP.md`, `docs/adr/008-web-autotest-contracts.md`, `docs/superpowers/plans/2026-12-02-web-autotests.md`.
- Добавлены: `src/testforge/account_lock.py`, `src/testforge/providers/deepseek.py`, `src/testforge/reporting/agent_actions.py`, `src/testforge/web_beta.py`, `src/testforge/web_cli.py`.
- Добавлены в `src/testforge/web_suites/`: `__init__.py`, `loader.py`, `manual_case.py`, `mcp_observer.py`, `models.py`, `profiles.py`, `results.py`, `runner.py`.
- Добавлены: `tests/integration/test_mcp_observer.py`, `tests/integration/test_web_runner_browser.py`; в `tests/unit/`: `test_account_lock.py`, `test_agent_actions.py`, `test_mcp_observer.py`, `test_web_beta.py`, `test_web_case_cli.py`, `test_web_cli.py`, `test_web_runner.py`, `test_web_suite_cli.py`, `test_web_suites.py`.

До создания этого handoff index и tracked working tree были чистыми. Локально остались 12 исключённых untracked файлов: 9 browser snapshots в `.playwright-mcp/` и 3 частных медицинских оригинала в `docs/medical data/`.
Их не публиковать, не открывать без нужды и не удалять. Эти две директории пока не gitignored: не использовать неограниченный `git add -A`.
`.env` ignored правилом `.gitignore:25`; `runs/` ignored правилом `.gitignore:57`. Профиль браузера находится вне checkout; кэши также остаются локальными.
`HANDOFF.md` создан после опубликованного коммита; отдельно не staged, не committed и не pushed.

В сессии W7 рабочая ветка и HEAD сохранены. Обновлены `HANDOFF.md`, `MEMORY.md`, Web-план и `_bmad-output/deferred-work.md`. Код в W7 не менялся. Отчёты двух запусков находятся в игнорируемом `runs/web/`. Удалений, нового коммита и публикации в этой сессии не было. Локальный `origin/master` сверен, GitHub повторно не опрашивался.

## Подтверждённые проверки и живые результаты

Полный локальный прогон перед публикацией: **673 passed, 1 skipped за 218.68 s, exit 0**. Команда из `implementation/`:

```powershell
python -B -m pytest -q -o faulthandler_timeout=20 -o pythonpath=src -p no:cacheprovider
```

Пропущен `tests/integration/test_mcp_observer.py:44`: отсутствовал `TESTFORGE_PLAYWRIGHT_MCP_CLI`. Это не успешная MCP-интеграция.
Windows sandbox блокировал Proactor socketpair; узкое разрешение loopback позволило выполнить offline-прогон. Staging и платные модели в него не входили.
Отдельно зафиксированы 57 локальных Web-тестов. `git diff --cached --check` и проверка коммита прошли; Ruff/mypy этим результатом не подтверждены.
При подготовке handoff тесты заново не запускались: выше результат предыдущей проверочной сессии, сверенный с её отчётом.

W6a: ручной login `runs/web/run-20261203-100055/result.json` и отдельный preflight `runs/web/run-20261203-100201/result.json` подтвердили повторное использование профиля.
W6b MCP принят по бизнес-проверкам двух отдельных браузерных flow с разными синтетическими документами, без reset:

- A: `runs/web/run-20261203-155607/result.json` остаётся **failed**, exit 1, `ALT_ANSWER_INVALID`. Отдельное чтение истории `runs/web/run-20261203-160128/result.json` подтвердило соответствующий вопрос, ALT 29 и дисклеймер. Точная причина исходной ошибки не установлена.
- B: `runs/web/run-20261203-160338/result.json` и `agent-actions.jsonl` реально **passed**, exit 0, 44 266 ms; ALT 37, disclaimer true, reset=false, ambiguous=false.

Штатный CLI с профилем прошёл **один** полный live smoke: `runs/web/run-20261203-174516/result.json`, schema v1, overall passed, native exit 0.
Четыре фазы: session 1 405 ms; upload 37 062 ms; review 125 ms; chat 7 906 ms. Один текущий вопрос проверил ALT 25 и дисклеймер; reset не выполнялся.
Ранее `runs/web/run-20261203-173448/result.json` завершился blocked с `missing_expected_account_id` до открытия браузера, beta-запросов и записей.
Один успешный CLI-прогон не доказывает повторяемость двух CLI-запусков. Статусы MCP A/B и ранней блокировки не переписывать.

## Действующий запуск и границы

Полный flow: `python -B -m testforge.cli web --target beta --use-profile`. Read-only preflight: та же команда с `--preflight`.
Для восстановления отсутствующего/истёкшего профиля предусмотрен отдельный `--login` с ручным входом. Любой beta-запуск требует соответствующего поручения.
Из checkout задать `$env:PYTHONPATH = Join-Path (Get-Location) 'src'`. CLI ожидает `E2E_EXPECTED_ACCOUNT_ID` в окружении процесса и сам `.env` не загружает.
Значение ранее восстановлено из совпадающих успешных W6a CLI-настроек и приватно сохранено в ignored `.env`; передавать его только утверждённым локальным способом без вывода. Не выводить/копировать содержимое `.env` в чат или документы.
Профиль: `%LOCALAPPDATA%\TestForge\profiles\ask-toby-beta`. Используется ранее подтверждённый выделенный Web-аккаунт; принадлежность служебным слотам A/B не установлена.
Guard проверяет активную сессию и точное совпадение ID до записи. Затем account lock защищает один аккаунт между процессами/checkout одного пользователя ОС на одном компьютере.
Lock не координирует другие компьютеры и внешние тесты. Не запускать Web и Telegram одновременно на том же аккаунте; новое окно записи согласовать отдельно.
Smoke использует синтетический `fixtures/documents/lab_report_001_biochem_normal.pdf` и expectation `fixtures/expectations/lab_report_001.yml`, ALT 25.
Runner ждёт новый API reply и проверяет assistant после текущего вопроса; ALT и disclaimer относятся к этому ответу. Это не доказывает, какая из одинаковых повторно загруженных копий PDF послужила источником.
Не делать автоматический повтор после неоднозначной записи/фонового ответа. Сначала проверить состояние. `e2e-reset` отложен; каждый запуск требует нового явного разрешения.
Beta пишет `result.json` v1, YAML runner — `suite-result.json`, Telegram сохраняет совместимость `trace.json` и `verification.json`; рядом создаётся безопасный `agent-actions.jsonl`.
Ранние записи «полный smoke из профиля не поддержан» устарели; поздний live CLI результат выше их заменяет. Статус текущего deployment beta из локального коммита не выводить.

## Приёмка Web W7 · 2026-12-04

Владелец утвердил один критичный сценарий Web и два новых последовательных успешных прогона штатного CLI с сохранённым профилем. Состав и порядок зафиксированы в [Web-плане](docs/superpowers/plans/2026-12-02-web-autotests.md#w7--критичный-web-beta-smoke). Для CLI использован существующий выделенный Windows-профиль TestForge. В песочнице `LOCALAPPDATA` указывает на другой каталог. Доступ к штатному профилю и beta был разрешён для этой серии. Каждый CLI-вызов запустил отдельный Chromium, проверил сессию и аккаунт и взял блокировку перед записью. Дополнительный preflight и reset не выполнялись.

Локальная проверка прошла с **57 passed in 5.63s**, exit 0. На Windows разрешён локальный socketpair для asyncio. Browser и staging заменены заглушками:

```powershell
python -B -m pytest -q -o faulthandler_timeout=15 -o pythonpath=src -p no:cacheprovider tests/unit/test_web_cli.py tests/unit/test_web_beta.py tests/unit/test_account_lock.py tests/unit/test_agent_actions.py
```

Оба живых запуска `python -B -m testforge.cli web --target beta --use-profile` завершились с exit 0 и `overall_status: passed`. Проверены `result.json` v1 и `agent-actions.jsonl` v1:

| Запуск | Session, upload, review, chat | Сумма фаз |
| --- | --- | --- |
| [run-20261204-102001](runs/web/run-20261204-102001/result.json) | 1 813 / 38 733 / 110 / 5 281 мс, все `passed` | 45 937 мс |
| [run-20261204-102117](runs/web/run-20261204-102117/result.json) | 889 / 37 921 / 78 / 5 125 мс, все `passed` | 44 013 мс |

Интервалы журналов не пересекаются. В каждом есть по одной успешной проверке сессии, выбору синтетического PDF, отправке вопроса и проверке ALT 25 и дисклеймера. Серия подтверждает повторяемость CLI на фиксированной фикстуре. Она не устанавливает, какую копию одинакового PDF Ask-Toby использовал при ответе. Исторические результаты W6 и их статусы сохранены. Внутренние расходы Ask-Toby не измерялись.

## Открытая работа

- W8 утверждён как ручной smoke на beta после подтверждённого деплоя Ask-Toby, выполняемый штатным CLI с текущего Windows-хоста и выделенного профиля. Сам Ask-Toby выкладывается с другого хоста. На момент проверки владелец подтвердил свободное окно и выделенный аккаунт; при возобновлении позже проверить доступность аккаунта заново. Авторизованная страница deployments показывает Vercel Preview/Production, но не подтверждает beta; `staging.md` описывает staging web и API отдельно на VPS; `https://beta.asktoby.pro/v1/health` вернул `status: ok`, версии не сообщил. GitHub-коннектор к `LedenevS/ask-toby` вернул 404. Сведений о конкретной выкладке пока нет; ждём ответа владельца Ask-Toby. Его подтверждение со временем/записью достаточно, SHA — при наличии. Локально подтверждены наличие профиля, синтетической фикстуры и настройки ожидаемого аккаунта; значение не раскрывалось. W8 smoke не начинался. Автоматизация и запуск на хосте деплоя не утверждены.
- Telegram отложен. Возвращаться только по отдельному поручению с отдельным handoff.
- W0–W3 и W4a завершены. W4a через DeepSeek необязателен. W4b/W4c/W4d и генерационная W5 отложены до подтверждённой потребности.
- Demo YAML остаётся loopback-набором. Поддержка авторизованной загрузки и асинхронного ответа beta в YAML требует отдельного решения. В локальных тестах W7 нет отдельных проверок отсутствующего дисклеймера и неоднозначной записи со счётчиком повторов. Открытые проверки указаны в [deferred-work](_bmad-output/deferred-work.md).

## Сьюты документов и Web-регрессии · 2026-12-04

Исходная цель — расширить подтверждённый Web smoke двумя наборами пользовательских проверок Ask-Toby в TestForge. `E2E-01` завершён. [Актуальный план](docs/superpowers/plans/2026-12-04-ask-toby-web-e2e-plan.md#проверяемые-требования) содержит требования D1–D3 к документам и показателям, R1–R3 к чатам, близким, анкете и памяти, I1–I2 к CLI, отчётам и совместимости W7. [Предыдущий план и черновые решения](docs/superpowers/plans/2026-12-04-ask-toby-web-suites.md) сохранены как история.

**Состояние черновика.** На 2026-12-04 локально сверены ветка `codex/ask-toby-web-e2e`, HEAD и локальный `origin/master` на `6b7936d902e2f5302a505011ae16aabd3eab4ffe`. Удалённая ветка TestForge в передаче не опрашивалась. Черновик включает изменённые `src/testforge/web_cli.py`, `src/testforge/web_beta.py`, `src/testforge/reporting/agent_actions.py` и соответствующие тесты. Новые незакоммиченные модули — `src/testforge/web_beta_documents.py`, `src/testforge/web_beta_regression.py` и одноимённые тесты в `tests/unit/`. Полный список даёт `git status --short --branch --untracked-files=normal` из `implementation/`.

**Проверки предыдущей попытки.** Исторический общий целевой pytest завершился с `119 passed, 4 failed`; отдельная проверка в Chromium на синтетических HTML-страницах прошла. Это результаты прежнего черновика, не текущая приёмка. Свежая сверка зафиксирована ниже. Живых прогонов новых suite на beta не было. [Runbook с командами черновика](docs/ASK_TOBY_WEB_BETA.md#сьюты-документов-показателей-и-web-регрессии)

**Источники Ask-Toby.** Владелец разрешил чтение локальной копии `C:\Users\paradise\Documents\ChatGPT\ask-toby`. При последней сверке она была на `main` (`489924b`). В ходе работы доступ GitHub-коннектора восстановился, и через него были прочитаны исходники и тесты `refactor`. Ранний `404` в истории W8 относится к прежней проверке. Для каждой используемой ссылки при сверке фиксировать ветку или ревизию. Развёрнутая версия beta требует отдельного подтверждения. W8 остаётся отдельной пострелизной проверкой.

## E2E-03 — локальная реализация · 2026-12-04

Локальная реализация D1–D3, R1–R3 и I1–I2 завершена в checkout `implementation/` на HEAD `6b7936d902e2f5302a505011ae16aabd3eab4ffe`; изменения не закоммичены. После централизованного исправления terminal phase финальный целевой набор из шести unit-файлов и трёх browser-модулей прошёл: 117 passed за 18.41 с (111 unit и 6 browser), exit 0. Для offline браузерных проверок использован разрешённый loopback. `web --help` завершился с exit 0 и показывает `--suite`; `git diff --check` завершился с exit 0.

Полный локальный прогон завершился с 728 passed, 1 skipped за 211.07 с, exit 0. Он стартовал на предыдущем интегрированном снимке, до последнего изменения, поэтому не заменяет финальный целевой прогон. Необязательная проверка MCP observer была пропущена по проектному условию: `TESTFORGE_PLAYWRIGHT_MCP_CLI` не задан.

D1 отклоняет старую review-ссылку до перехода, сверяет batch ID и ждёт точный готовый регион `Резюме`. D2 связывает дату и точную ссылку карточки с ID новой загрузки. D3 требует ALT, дату и document ID в одной записи истории. R1/R3 проверяют ошибки и загрузку; отмена анкеты не отправляет запрос изменения. R2 проходит выбор «Я», переход к синтетическому близкому и возврат к «Я»; отсутствие близкого даёт `blocked`. I1 сохраняет порядок фаз, стабильные коды и `test_id=web-beta-<phase>` в журнале schema v1 при прежнем `result.json`. I2 подтверждён отдельными W7 тестами; прежние W7 live-отчёты не изменены.

Результаты живых прогонов приведены в разделе приёмки E2E-03 на beta.

## Приёмка E2E-03 на beta · 2026-12-04

- Сохранённая сессия прошла проверку в `run-20261204-153332`. Повторный вход не потребовался.
- `web-regression` прошёл с кодом выхода 0. Пройдены `session`, `chat_history`, `family` и `profile_memory`. [Отчёт](runs/web/run-20261204-153344/result.json)
- `documents-markers` завершился с кодом выхода 1 и `MARKERS_FAILED`. Пройдены `session`, `upload`, `review` и `archive`. Beta приняла один синтетический PDF `lab_report_004_mixed_flags.pdf`. [Отчёт](runs/web/run-20261204-153401/result.json)
- При проверке в режиме чтения на экране нашли три списка показателей. Playwright остановился на неоднозначном локаторе списка, прежде чем начать поиск АЛТ. В истории нашли запись с АЛТ 58 от 5 ноября 2026 года и ссылкой на документ из архива.
- Исправленная фаза `markers` прошла в режиме чтения на единственной архивной карточке с датой синтетического PDF. Полный отчёт первого `documents-markers` сохраняет статус `failed`. Для единого зелёного отчёта нужен полный прогон с новой загрузкой в согласованное окно.

### Отдельная точка продолжения W8

W8 продолжать в checkout `implementation/` на ветке `codex/ask-toby-web-e2e`. На 2026-12-04 проверены HEAD и локальный `origin/master`: `6b7936d902e2f5302a505011ae16aabd3eab4ffe`; удалённую ветку в W8 не сверяли. Отчёты W7 `102001` и `102117` прочитаны: schema v1, `overall_status: passed`, фазы `session/upload/review/chat` прошли, журналы присутствуют. W7 повторно не запускали; это не evidence W8. Владелец утвердил ручной W8 на beta после подтверждённого деплоя Ask-Toby с другого хоста. Свободное окно и аккаунт были подтверждены для текущего момента; если продолжать позже, проверить их доступность заново. GitHub deployments показывает Vercel Preview/Production, без подтверждения beta; staging-документ описывает web и API отдельно на VPS; health endpoint beta вернул `status: ok` без версии. GitHub-коннектор вернул 404. Сведений о конкретной выкладке пока нет, ждём ответа владельца Ask-Toby. Его подтверждения со временем/записью достаточно, SHA — при наличии. Локально подтверждены профиль, синтетическая фикстура и настройка ожидаемого аккаунта, значение не раскрывалось. W8 smoke пока не начинался.

Проверка `python -B -m testforge.cli web --help` завершилась с exit 0 и показывает только target `beta`. В каждом W7 журнале по одному успешному `check_session`, `select_file`, `send_message`, `check_answer`, `assert_disclaimer`; failed/blocked событий нет, интервалы не пересекаются. Первый предложенный W8 smoke — один запуск штатного CLI с `--target beta --use-profile` после подтверждения выкладки и окна аккаунта. Сохранить exit code, `result.json` и `agent-actions.jsonl`, связав их с подтверждённым деплоем. Один прогон предложен только как первый; не фиксировать число прогонов для будущих релизов. Автоматизация и работа на хосте выкладки Ask-Toby вне согласованного ручного процесса.

Для нового ручного smoke использовать [runbook beta](docs/ASK_TOBY_WEB_BETA.md) и штатный CLI с `--use-profile`. Окно записи W7 относится только к двум выполненным прогонам. Новые записи требуют отдельного согласованного окна. При `blocked`, `failed` или неоднозначной записи остановить серию и проверить состояние аккаунта перед следующим запуском.

## E2E-02 сверка · 2026-12-04

- Ветка `codex/ask-toby-web-e2e`; HEAD и локальный `origin/master` — `6b7936d902e2f5302a505011ae16aabd3eab4ffe`. Ask-Toby `refactor` проверен на `4a21ef80e46b9afaed30efd27406bb935222750b`. CLI help завершился с exit 0 и показывает `--suite`.
- Целевой pytest завершился с exit 1: 92 passed, 4 failed. Все четыре сбоя в regression doubles `tests/unit/test_web_beta_regression.py`: empty states и выбор карточки. Проверка видимости переключателя остаётся латентным пробелом после исправления выбора карточки, а не причиной четырёх наблюдавшихся сбоев. Сверка потребовала loopback вне песочницы и использовала beta заглушки. Chromium и live beta не запускались.
- Оставить именованный beta CLI suite, профиль, account guard/lock и schema v1 `result.json`; YAML-контракт ADR-008 не менять. W7 остаётся отдельной принятой командой с фазами `session`, `upload`, `review`, `chat` и journal событиями `check_answer`, `assert_disclaimer`.
- E2E-03 начать с локальных regression doubles и тестов R1–R3. Затем уточнить D1 review identity/content и старый batch, D2 точную ссылку и wrong-document с той же датой, сохранить D3 проверки даты/ALT/document ID. Для I1 привязать безопасный journal к фазам и проверить success/failure/blocked и неполные отчёты обоих suite. Точный порядок и команда pytest записаны в [плане](docs/superpowers/plans/2026-12-04-ask-toby-web-e2e-plan.md).
- Live-приёмка новых suite остаётся открытой до согласованного окна. R2 требует подготовленного синтетического близкого. W8 проверяется отдельно после подтверждения выкладки.

## Web UI продолжение · 2026-12-04

### Статус и согласованный scope

UI существует только как документированный план; файлы приложения и тесты не созданы. План: [2026-12-04-testforge-web-ui.md](docs/superpowers/plans/2026-12-04-testforge-web-ui.md). План прошёл только текстовую проверку `git diff --check`; в рамках подготовки handoff тесты и live/browser действия не запускались.

Панель должна покрыть локальный dashboard; регистрацию продукта названием + HTTP(S) URL; прикрепление существующего совместимого suite/profile; просмотр набора и тестов; запуск beta fixed suites целиком или полного/одного теста YAML-suite; статусы, elapsed/step timing, безопасный journal/report, историю и ручной повтор. AI provider/model/API URL — только UI-заглушка: без credentials, сетевых вызовов и участия AI в тестовом запуске. Один локальный пользователь, один Uvicorn worker и один execution worker.

### Решения реализации

- FastAPI + Jinja + SQLite stdlib, небольшой Fetch polling; `testforge ui` слушает только loopback и запускается без autoreload.
- UI и CLI используют общий синхронный execution entry; существующие runner, RunStore, account guard/lock и origin/path policy сохраняются. Run metadata включает snapshot продукта/suite/test и artifact ID; запись ID в SQLite происходит до открытия браузера.
- Фиксированные beta suites W7, `documents-markers`, `web-regression` запускаются целиком. YAML suites читаются из существующего каталога и разрешают full suite или allowlisted `test_id`. UI не принимает произвольные file paths/commands/YAML.
- Generic результат — `suite-result.json`; beta — `result.json`. Публиковать terminal status после возврата worker и чтения полного артефакта. Journal `sequence` — только cursor; пары связывать по `(test_id, step, action_type, attempt)` со stack для повторов.
- Все state-changing действия — same-origin POST; GET только читает. Busy — `409`. При restart старые queued/running становятся interrupted, без автоматического повтора. Отчёты и история переживают product rename через immutable snapshot.
- URL сам не проверяется сетью и не входит в аккаунт. Профиль `unknown` не блокирует попытку; readiness появляется только из результата login/preflight/guarded runner. Live Ask-Toby — отдельно, в согласованное окно, на synthetic account, без retry/reset.

### Git и соседняя работа

Локальная сверка из `implementation/` на 2026-12-04: branch `codex/ask-toby-web-e2e`; HEAD `6b7936d902e2f5302a505011ae16aabd3eab4ffe`; локальный `origin/master` на том же SHA. Это локальные refs, remote не опрашивали. `git status --short --branch` показывает много существующих modified/untracked файлов, включая E2E-03 и `HANDOFF.md`; ничего не удалять, не сбрасывать и не откатывать. Перед следующим действием заново прочитать status.

Ранее записанные beta результаты остаются историческими и относятся к указанным run artifacts: W7 отчёты `run-20261204-102001` и `run-20261204-102117` прошли; E2E-03 `run-20261204-153344` (`web-regression`) прошёл, `run-20261204-153401` (`documents-markers`) завершился `MARKERS_FAILED`. Исправленная фаза позже прошла отдельно в read-only режиме, но полный report остаётся failed. W8 отдельно ожидает подтверждённую выкладку Ask-Toby. Reset не запускали. Для будущих beta write прогонов заново согласовать окно и проверить состояние synthetic account. См. секции «Приёмка Web W7», «Приёмка E2E-03 на beta» и «Отдельная точка продолжения W8» выше.

### Следующий шаг (только после отдельного запроса владельца)

Начать строго с этапа 1 плана: проверить status, сохранить существующие правки; добавить optional `web-ui` extra и `testforge ui`; создать минимальный `create_app(data_dir=...)` и пустой dashboard; bind `127.0.0.1`, один worker, без autoreload. Gate этапа — offline FastAPI TestClient для root и проверка CLI без extra. Browser и Ask-Toby live для этого этапа не нужны. Не переходить к этапам 2–6 без отдельного поручения.

**Копируемый prompt:**

> Продолжи TestForge Web UI по утверждённому плану `implementation/docs/superpowers/plans/2026-12-04-testforge-web-ui.md`. Выполни только этап 1 после проверки `git status --short --branch`; сохрани все незакоммиченные и untracked изменения. Сначала прочитай `AGENTS.md`, `implementation/AGENTS.md`, `implementation/MEMORY.md` и этот handoff. Sol ведёт архитектурные решения и итоговую проверку; Luna (`gpt-6-luna`) выполняет рутинный код. Нужен `testforge ui` на loopback, один worker, без autoreload, пустой FastAPI/Jinja dashboard и offline TestClient/CLI parity checks. Browser/Ask-Toby live, beta write и следующие этапы не запускай. Ничего не удаляй.
