# TestForge Web UI Implementation Plan

> **Для исполнителей:** выполняй этапы по порядку, без live Ask-Toby. Live smoke возможен только в отдельное согласованное окно.

**Цель:** дать одному локальному пользователю браузерную панель TestForge для регистрации продукта, привязки набора, запуска набора или отдельного YAML-теста, наблюдения за результатом и просмотра истории.

**Архитектура:** FastAPI с Jinja-шаблонами и небольшим JavaScript для polling; один Uvicorn worker, без autoreload. SQLite хранит продукты, suite-привязки, историю запусков и настройки. Существующий runner, RunStore, отчёты и безопасный journal остаются источниками исполнения. Один управляемый поток обслуживает запуск или локальный вход; SQLite job claim и gate не допускают параллельной работы.

**Стек:** FastAPI, Uvicorn, Jinja2, SQLite stdlib, Pydantic, Playwright, Fetch API.

**Спецификация:** design brief задачи TestForge Web UI от 2026-12-04; отдельного спецификационного файла пока нет.

## Глобальные ограничения

- Локальная демо-версия, один пользователь, один Uvicorn worker и один execution worker.
- Фиксированные beta-наборы W7, `documents-markers`, `web-regression` доступны только целиком. В других YAML-suite UI разрешает запустить весь набор или выбрать один test по `test_id`.
- Каталог YAML: `fixtures/web/suites/*.yml` и `*.yaml`; профили — только известные записи `config/web/profiles`. Offline demo использует существующие `demo-search.yml` и профиль `demo`; Ask-Toby beta доступен как фиксированная конфигурация.
- Новый продукт задаётся именем и HTTP(S) URL. Сохранение URL не создаёт suite, не входит в аккаунт и не запускает проверку. Не делать DNS/network probe при регистрации.
- Привязка требует совместимого существующего suite/profile. Canonical origin продукта должен совпасть с origin `base_url` профиля. URL path показывается как введённая стартовая страница; navigation по-прежнему определяется suite и профилем.
- Runner сохраняет текущие origin/path protections. Первый custom fixture — локальная тестовая страница.
- Live Ask-Toby сохраняет действующий account guard и lock. Запись — только в согласованное тихое окно; без retry/reset.
- Все изменяющие состояние формы вызывают same-origin POST; GET только читает. UI принимает только известные ID, никогда shell-команды, пути файлов, произвольные env или YAML payload.
- AI-настройки — заглушка provider/model/API URL. Не хранить credentials, не вызывать сеть и не создавать видимость работающего AI.
- При старте прежние `queued`/`running` становятся `interrupted`. Автоповтора нет; пока процесс жив, новый запуск отклоняется.
- Не сохранять stdout, cookie, session/account ID, page content или секреты в journal/HTML.

## Файловая карта

- `implementation/pyproject.toml` — extra `web-ui` с FastAPI/Uvicorn/Jinja2 и Playwright; CLI без extra остаётся доступен.
- `implementation/src/testforge/cli.py` — команда `testforge ui`, bind на `127.0.0.1`, один worker, без autoreload.
- `implementation/src/testforge/web_ui.py` — фабрика приложения и маршруты: `GET /`, `GET/POST /products`, `GET/POST /products/{id}`, `GET /products/{id}/suites/{attachment_id}`, `POST /products/{id}/runs`, `GET /runs/{id}`, `GET /api/runs/{id}`, `GET/POST /settings`, `POST /profile/login`.
- `implementation/src/testforge/web_ui_store.py` — SQLite schema/store, атомарный claim job, immutable snapshot запуска и восстановление interrupted.
- `implementation/src/testforge/web_ui_runner.py` — allowlisted catalog/profile, origin compatibility, single worker/gate и адаптер запуска.
- `implementation/src/testforge/web_execution.py` — общий синхронный execution entry для CLI и UI; создаёт RunStore run dir и сохраняет текущий CLI outcome.
- `implementation/src/testforge/templates/{base,dashboard,product_form,product_detail,suite_detail,run_detail,settings}.html` и `implementation/src/testforge/static/{web-ui.js,web-ui.css}` — страницы и polling.
- `implementation/tests/unit/test_web_ui_store.py`, `test_web_ui_runner.py`, `test_web_ui_routes.py`, `test_web_execution.py`; `implementation/tests/integration/test_web_ui_demo.py` — offline checks.
- `implementation/README.md` — установка, запуск, demo и границы беты.

**Хранение:** DB — `implementation/runs/ui/testforge.sqlite3`; артефакты каждого исполнения остаются в `implementation/runs/web/<id>`.

## Review Focus

1. URL с userinfo, query/fragment, не HTTP(S), некорректным authority или необычным hostname. Task 2 тестирует разбор без DNS; Task 3 — origin mismatch.
2. Подменённый payload выбирает произвольный YAML/profile/test/path. Task 3 проверяет catalog allowlist и допустимый `test_id`; UI не принимает file path.
3. Одновременные run/login запросы или исключение worker. Task 4 проверяет атомарный claim, `409` для занятого слота и освобождение gate.
4. Restart при активном запуске и отсутствующие/повреждённые артефакты. Tasks 2/5 проверяют `interrupted` и безопасную историю без автоповтора.
5. Секреты/небезопасный контент попадают в UI или journal. Tasks 4/5 проверяют allowlisted metadata и отсутствие credentials, account/session IDs, stdout и page content.

---

### Этап 1: Установка и пустой dashboard

**Файлы:** `implementation/pyproject.toml`, `implementation/src/testforge/cli.py`, `implementation/src/testforge/web_ui.py`, `implementation/tests/unit/test_web_ui_routes.py`.

- [ ] Добавить extra `web-ui` и команду `testforge ui`; extra включает зависимости для существующего Playwright runner.
- [ ] Создать `create_app(data_dir=...)`, root dashboard и запуск Uvicorn на loopback с одним worker и без autoreload.
- [ ] Добавить smoke через FastAPI TestClient: root возвращает страницу; штатный CLI без extra не ломается.

**Приёмка:** `pip install -e '.[web-ui]'` и `testforge ui` открывают пустой dashboard локально.

### Этап 2: Продукты и устойчивое локальное хранилище

**Файлы:** `implementation/src/testforge/web_ui_store.py`, `web_ui.py`, `templates/base.html`, `dashboard.html`, `product_form.html`, `product_detail.html`, `static/web-ui.css`, `tests/unit/test_web_ui_store.py`.

- [ ] Создать таблицы `products`, `attachments`, `runs`, `preferences` через идемпотентную schema init. SQLite хранить в `runs/ui/testforge.sqlite3`.
- [ ] Реализовать просмотр, добавление и переименование продукта: имя и URL. Удаление продукта не входит в бета-сценарий.
- [ ] Валидировать HTTP(S), authority, отсутствие userinfo/query/fragment. Не резолвить DNS и не отправлять запрос к URL. Допускать localhost для offline fixture.
- [ ] Показывать список, форму и product detail с текстом: сохранённый URL сам не прикрепляет suite и не запускает тест.
- [ ] Проверить CRUD, повторное открытие DB, malformed URL, HTML escaping и отсутствие сетевого вызова.

**Приёмка:** продукт переживает перезапуск, не создавая suite или run.

### Этап 3: Suites, отдельный test и профиль

**Файлы:** `implementation/src/testforge/web_ui_runner.py`, `web_ui.py`, `templates/product_detail.html`, `suite_detail.html`, `tests/unit/test_web_ui_runner.py`.

- [ ] Показать фиксированные W7 beta suites и список YAML `fixtures/web/suites`; YAML читать и проверять существующим `load_suite`, профили получать только из известного каталога.
- [ ] Добавить suite detail: описание и tests, ожидаемые шаги. Для YAML предложить `Весь suite` либо один test по allowlisted `test_id`; W7 оставить только целиком.
- [ ] Проверить совместимость canonical origin продукта и profile `base_url`; mismatch блокирует attachment/run. URL path отображать как label, не менять шаги сценария.
- [ ] Профиль показывать только как `configured`/`unknown`; readiness выводить только из ранее полученного login/preflight результата. `unknown` не блокирует попытку: guarded runner сам проверит профиль, а отказ покажет реальную причину. GET страницы ничего не проверяет в Ask-Toby.
- [ ] Проверить неизвестные suite/profile/test ID, malformed YAML, origin mismatch и попытку передать произвольный путь.

**Приёмка:** можно привязать только catalog suite и подходящий profile; продуктовый URL не означает вход или готовность.

### Этап 4: Единый runner и эксклюзивная работа

**Файлы:** `implementation/src/testforge/web_execution.py`, `web_cli.py`, `web_ui_store.py`, `web_ui_runner.py`, `tests/unit/test_web_execution.py`, `tests/unit/test_web_cli.py`.

- [ ] Вынести синхронный execution entry для run dir, `AgentActionJournal` и отчёта. CLI делегирует ему без смены аргументов, exit codes, сообщений и `runs/web/<id>/result.json`.
- [ ] Entry принимает только catalog target, suite ID и optional YAML `test_id`; создаёт run dir через RunStore. UI не передаёт paths/commands. Generic test запускается существующим Python Playwright engine; beta вызывает существующую profile capability.
- [ ] До открытия браузера записать run dir ID и immutable run snapshot в SQLite. Worker thread запускает async API через отдельный event loop; UI получает artifact ID и может читать journal во время исполнения. Login capability занимает тот же единственный worker/gate.
- [ ] Атомарно claim-ить единственный job slot до scheduling. Busy POST отвечает `409`; GET не меняет состояние.
- [ ] Terminal для beta выставлять только после возврата worker и чтения полного `result.json`: report может записываться неатомарно, а terminal journal event появляется раньше. Suite writer также считать готовым только после возврата worker. Снять gate после записи terminal metadata.
- [ ] Journal polling: `sequence` — только порядок/cursor. Start/end связывать по `(test_id, step, action_type, attempt)`, со stack при повторе tuple; parent `run` span не считать текущей фазой.
- [ ] Сохранять snapshot названия/URL продукта, suite/test selection и artifact run ID; переименование продукта не меняет прошлую историю.
- [ ] При startup `queued`/`running` отметить `interrupted`, artifacts оставить, автоповтор не выполнять.
- [ ] Проверить CLI parity на mocks, test-level execution, исключения, конкурентный POST, worker release и restart recovery. Live Ask-Toby не запускать.

**Приёмка:** CLI и UI используют один execution entry; в процессе выполняется максимум один run/login.

### Этап 5: Запуск, live status, report и история

**Файлы:** `implementation/src/testforge/web_ui.py`, `web_ui_store.py`, `templates/{dashboard,product_detail,run_detail}.html`, `static/web-ui.js`, `tests/unit/test_web_ui_routes.py`.

- [ ] Запуск из product detail создаёт snapshot и redirect на `GET /runs/{id}`. Повтор создаёт новый run с теми же выбором и настройками.
- [ ] `GET /api/runs/{id}` возвращает только status, текущую фазу, elapsed time и allowlisted progress. Polling использует ограниченный интервал; fake progress не рисовать.
- [ ] После worker return читать beta `result.json` schema v1 (`overall_status`, allowlisted `steps` с status/duration/code) либо generic `suite-result.json` schema v1; адаптер нормализует их в UI status/step view, сохраняя исходные artifacts. Journal schema v1 отображать как список безопасных действий. Для отсутствующего/повреждённого файла показывать недоступность артефакта, не traceback.
- [ ] История dashboard/product показывает время, snapshot title/URL, suite/test, status, duration и artifact ID. Run detail не зависит от текущего имени продукта.
- [ ] Протестировать `queued/running/passed/failed/blocked/interrupted`, отказ второго запуска, неизвестный run ID, отсутствующий/повреждённый report, retry как новый run и отсутствие небезопасных полей/HTML.

**Приёмка:** пользователь видит реальное состояние и измеренные длительности, открывает прежний результат и явно запускает повтор.

### Этап 6: Login capability, settings stub и offline demo

**Файлы:** `implementation/src/testforge/web_ui.py`, `web_ui_runner.py`, `web_ui_store.py`, `templates/settings.html`, `tests/integration/test_web_ui_demo.py`, `implementation/README.md`.

- [ ] `POST /profile/login` запускает существующую dedicated-profile login capability внутри единственного worker. UI сообщает пользователю о ручном входе в открывшемся браузере; пароль/cookie/account ID не принимаются.
- [ ] Сохранять account guard/lock и текущую проверку expected account ID. Login/preflight результат обновляет badge; профиль неизвестен или не готов — Ask-Toby run остаётся blocked с инструкцией.
- [ ] Settings сохраняют только provider/model/API URL; credential поля, сетевой вызов и проверка API отсутствуют.
- [ ] Offline integration: поднять `demo-search` fixture на `http://127.0.0.1:8765`, зарегистрировать URL, привязать suite/profile `demo`, запустить весь suite и каждый отдельный test, наблюдать terminal status/duration, открыть `suite-result.json`/journal, повторить запуск и проверить path/origin block.
- [ ] README: `pip install -e '.[web-ui]'`, `testforge ui`, demo шаги, suite attachment vs URL, login/profile и ограничения беты.
- [ ] Финальный gate — unit и offline fixture checks. Live Ask-Toby smoke оставить отдельно, только по действующему runbook и в согласованное окно.

**Приёмка:** пользователь проходит demo-путь из браузера, включая run одного YAML test. Живой аккаунт не затрагивается.

## Готовность беты

- Все шесть этапов приняты offline; UI запускается одним процессом на loopback без autoreload.
- W7, `documents-markers` и `web-regression` — только full suite; прочие YAML — full suite либо один test; CLI сохраняет индивидуальный запуск. Generic result сохраняется в `suite-result.json`, beta result — в `result.json`.
- История переживает restart; незавершённый run становится `interrupted`, без автоповтора.
- Run detail использует immutable snapshot и полный report только после worker return.
- Live beta smoke не входит в локальный demo gate.
