# TestForge — передача следующей сессии

Дата: 2026-12-07, Europe/Minsk. Проект: `testforge`, версия `0.1.0`, рабочий пакет `implementation/`.
Репозиторий: [ledenevv/testforge](https://github.com/ledenevv/testforge). Этот документ передаёт состояние; он не разрешает следующий milestone или live-запуск.

## Текущая точка продолжения · 2026-12-07

Владелец утвердил Ask-Toby как первый пилот, локальный запуск, ручной вход в выделенную сессию, отдельно согласуемую запись, WebSuite YAML и BYOK с DeepSeek плюс провайдером команды пилота. [Спецификация](docs/superpowers/specs/2026-12-07-testforge-product-design.md) хранит продуктовые и архитектурные границы. [Roadmap](docs/superpowers/plans/2026-12-07-testforge-roadmap.md) задаёт порядок реализации.

**Актуальная точка:** TF-07 завершён локально/mock; [подтверждённый результат](#результат-tf-07) приведён ниже. Следующий отдельный milestone — TF-08, граница доступа для наблюдения. Следующие записи TF-00–TF-06 сохраняют историю и прежние открытые ограничения.

Для пилота приоритетен положительный пользовательский сценарий. На этапе достаточно короткого smoke или целевых тестов штатного пути и минимальных проверок критичных отказов. Объём приёмки зафиксирован в roadmap.

**TF-00 завершён 7 декабря 2026 года (Europe/Minsk).** Корень Git и рабочий каталог команд — `C:\Users\paradise\Documents\ChatGPT\Testforge`. Единственный worktree на `master`, HEAD `f6c911605cb3401da05fdae6941e837a1050e064`. Git показывает 70 отсутствующих отслеживаемых путей в корне и неотслеживаемый `implementation/`. Перед правками документации с HEAD совпали все 109 проверенных файлов после нормализации окончаний строк. Сравнение брало пакет, тесты, README и pyproject из `implementation/`, а демо-профиль и Web-фикстуры из корня. Выбранные unit-тесты дали 196 passed в предыдущей сессии аудита.

- Подтверждённый код — `implementation/src/testforge/`, тесты — `implementation/tests/`. Оставаться в корне Git при запуске CLI. Задать `$env:PYTHONPATH = Join-Path (Get-Location) 'implementation/src'`. Профиль выбирается из `config/web/profiles/demo.yml`, набор и HTML — из `fixtures/web/`. [PowerShell quick start](implementation/README.md#local-web-quick-start).
- Python 3.12.5 импортировал `implementation/src/testforge/__init__.py`. `python -B -m testforge.cli web --help` и `python -B -m testforge.cli web suite validate fixtures/web/suites/demo-search.yml` вернули 0. Валидатор нашёл два теста. Штатный загрузчик прочитал профиль `demo` для `http://127.0.0.1:8765`.
- `python -B -m pytest -q -c implementation/pyproject.toml -p no:cacheprovider --basetemp $tfTemp implementation/tests/unit/test_web_suites.py implementation/tests/unit/test_agent_actions.py` — 29 passed. `$tfTemp` — новый временный каталог, точная команда в quick start.
- Playwright 1.65.3 установлен. `python -B -m playwright install --list` вернул 1 с `ENOENT` при чтении кэша песочницы. Chromium для этой среды не подтверждён, браузерный прогон отложен до настройки Chromium. Офлайн-тесты TF-00 прошли без браузера. `run --mode mock` для существующего Telegram-сценария по-прежнему печатает `Command not implemented yet` и возвращает 0. На этот код выхода нельзя опираться как на результат прогона.
- Правки документации без коммита: `README.md`, `implementation/README.md`, `HANDOFF.md`, `MEMORY.md` и roadmap. Существующий split layout выбран как локальная рабочая база. Он остаётся открытым вопросом для переноса изменений через Git. Этап не требовал перемещения файлов или live-запуска.

### Результат TF-01

**TF-01 завершён 7 декабря 2026 года.** Синхронный сервис [web_execution.py](implementation/src/testforge/web_execution.py) используется штатным Web CLI и доступен будущему UI. `run_web_suite(profile, suite, suite_bytes=..., test_id=...)` принимает валидированные профиль и набор, а также исходные байты этого набора для SHA-256. `run_beta_check(suite=..., use_profile=True)` запускает фиксированный набор целиком через действующий beta runner с проверкой аккаунта и блокировкой записи. `RunOutcome` возвращает `exit_code`, `terminal_status`, `artifact_id` и внутренний `report_path`. Коды `0/1/2` соответствуют `passed/failed/blocked`. Некорректный выбор отклоняется до создания каталога запуска. Для TF-05 отдельно понадобится сохранить artifact ID до открытия браузера.

- Целевой офлайн-прогон из корня workspace с `PYTHONPATH=implementation/src` и Windows loopback: **147 passed**. Запускать `python -B -m pytest -q -c implementation/pyproject.toml -p no:cacheprovider --basetemp $tfTemp` и передать файлы из `implementation/tests/unit/`: `test_web_execution.py`, `test_web_suite_cli.py`, `test_web_cli.py`, `test_run_store.py`, `test_agent_actions.py`, `test_web_suites.py`, `test_web_beta.py`, `test_web_beta_regression.py`, `test_account_lock.py`. Для `$tfTemp` использовать новый каталог, как в quick start выше. Проверены полный и одиночный выбор, один вызов runner, коды выхода, старые имена отчётов и безопасный журнал. `web suite validate` принял оба демо-теста. Неизвестный `--test` вернул `2`.
- Широкий офлайн unit-прогон из корня дал **593 passed, 60 failed**. Все 60 отказов совпали по идентификаторам тестов с базовым запуском. Они связаны с путями к Telegram-фикстурам и рубрикам в split layout. Browser и live Ask-Toby в TF-01 не запускались.
- Ветка `master`, база `f6c9116`. Изменения локальные в `implementation/src/testforge/{web_execution,web_cli}.py`, двух целевых тестовых файлах, roadmap, HANDOFF и `_bmad-output/deferred-work.md`. Следующий этап в отдельном чате — [TF-02](docs/superpowers/plans/2026-12-07-testforge-roadmap.md#tf-02--локальный-каркас-интерфейса). Начать с офлайн TestClient-проверки dashboard и отклонения чужого `Host`.

### Результат TF-02

**TF-02 завершён 7 декабря 2026 года.** Из корня workspace установить `python -m pip install -e './implementation[web-ui]'`, запустить `testforge ui` и открыть `http://127.0.0.1:8766/`. Порт `8765` остаётся у демо-фикстуры. Uvicorn слушает `127.0.0.1`, использует один worker и запускается без autoreload. [Локальная инструкция](implementation/README.md#local-dashboard)

- [Фабрика](implementation/src/testforge/web_ui.py) `create_app(data_dir)` передаёт `Path` через `app.state.data_dir`. На Windows CLI выбирает `%LOCALAPPDATA%\TestForge\ui`. Создание приложения и GET не создают каталог. Dashboard рендерится из [шаблона Jinja](implementation/src/testforge/templates/dashboard.html), входные значения экранируются. HTTP-политика допускает один `Host: 127.0.0.1:8766`, GET/HEAD и POST. Для POST требуется один `Origin: http://127.0.0.1:8766` и поле формы `csrf_token`, совпадающее с токеном из `app.state.csrf_token`. На публичном dashboard формы пока нет.
- Установка extra прошла. Реальный запрос к установленной штатной команде вернул 200 и текст пустой панели, запрос с чужим `Host` вернул 400. В собранном wheel найден шаблон. В базовом окружении `ui --help` и `web suite validate fixtures/web/suites/demo-search.yml` вернули 0, `ui` без extra вернул 1 с подсказкой установки.
- Целевой офлайн-прогон из корня с `PYTHONPATH=implementation/src`, свежим `$tfTemp` и Windows loopback вернул 0, **160 passed**. Использована та же команда pytest и девять файлов из TF-01 с добавлением `test_web_ui_routes.py` и `test_web_ui_cli.py`. Тестовый POST проверяет чужой Origin, отсутствующий токен и корректную форму. Chromium и Ask-Toby live не запускались.
- HEAD `f6c911605cb3401da05fdae6941e837a1050e064`, `master`, рабочий каталог команд `C:\Users\paradise\Documents\ChatGPT\Testforge`. Изменения локальные в `implementation/pyproject.toml`, `implementation/README.md`, `implementation/src/testforge/{cli.py,web_ui.py,templates/dashboard.html}`, новых UI-тестах, roadmap, HANDOFF и MEMORY. Существующий split layout сохраняется.
- Следующий этап в отдельном чате — [TF-03](docs/superpowers/plans/2026-12-07-testforge-roadmap.md#tf-03--реестр-проектов). Начать с тестов URL и сохранения проекта после перезапуска, используя временный `data_dir`. Для формы проекта использовать существующую POST-политику.

### Результат TF-03

**TF-03 завершён 7 декабря 2026 года.** В локальной панели `testforge ui` можно создать проект по имени и HTTP(S) URL, открыть его карточку и переименовать. Регистрация сохраняет только запись проекта и не обращается к цели. [Инструкция запуска](implementation/README.md#local-dashboard)

- [ProjectStore](implementation/src/testforge/web_ui_store.py) хранит `Project(id, name, origin, start_path)` в таблице `products` файла `data_dir/testforge.sqlite3`. На Windows штатное расположение — `%LOCALAPPDATA%\TestForge\ui\testforge.sqlite3`. ID — стабильный целочисленный первичный ключ SQLite. Таблица создаётся идемпотентно при первой валидной регистрации. Пустая панель и карточка отсутствующего проекта не создают каталог или базу.
- `parse_project_url(url)` возвращает канонический origin и исходный path, заменяя пустой путь на `/`. Схема и хост нормализуются, стандартный порт опускается, нестандартный сохраняется. Userinfo, query и fragment отклоняются. Для сравнения с `WebProfile.base_url` в TF-04 применить ту же канонизацию. Хранимый путь предназначен для отображения. Навигацию по-прежнему задают профиль и suite.
- В целевом офлайн-прогоне **194 passed за 5.66 с, exit 0**. Из корня workspace задать `PYTHONPATH=implementation/src` и использовать Python с extra `web-ui`. Команда `python -B -m pytest -q -c implementation/pyproject.toml -p no:cacheprovider --basetemp $tfTemp` получила те же 11 unit-файлов, что TF-02. Для `$tfTemp` использован новый временный каталог. Проверены сохранение и переименование после повторного открытия, отклонение неверных URL и POST, экранирование и отсутствие запросов к цели.
- Штатный `python -B -m testforge.cli ui` прошёл HTTP smoke на loopback с временным `LOCALAPPDATA`. Создание, переименование, перезапуск, список и карточка подтверждены, exit 0. Wheel содержит хранилище и три шаблона. Chromium и Ask-Toby live не запускались.
- Ветка `master`, HEAD `f6c911605cb3401da05fdae6941e837a1050e064`. Локальные правки в `implementation/src/testforge/{web_ui.py,web_ui_store.py,templates/}`, `implementation/tests/unit/test_web_ui_routes.py`, README пакета, roadmap, HANDOFF и MEMORY. Split layout сохранён. Следующий этап в отдельном чате — [TF-04](docs/superpowers/plans/2026-12-07-testforge-roadmap.md#tf-04--каталог-и-привязка-тестов). Начать с demo profile и suite, сверить origin проекта и профиля, проверить отказ при несовпадении.

### Результат TF-04

**TF-04 завершён 7 декабря 2026 года.** В карточке проекта можно привязать `demo-search` с профилем `demo` и открыть предварительный просмотр всего набора или одного теста. Для проекта `https://beta.asktoby.pro` доступны три фиксированных набора с профилем `ask-toby-beta`. Их можно выбрать целиком. Просмотр показывает названия тестов и порядок действий. [Инструкция](implementation/README.md#local-dashboard)

- [Каталог](implementation/src/testforge/web_ui_catalog.py) читает наборы `.yml` и `.yaml` из `fixtures/web/suites` и профили `.yml` из `config/web/profiles`. Имя файла должно совпадать с YAML `id`. Привязка сохраняет пару ID в таблице `attachments` по ключу `(product_id, suite_id, profile_id)`. Повторная привязка идемпотентна. Старые базы с одной таблицей `products` поддерживаются. Загрузка файлов и сравнение канонических origins выполняются при привязке и каждом открытии выбора.
- Для TF-05 использовать `WebCatalog(workspace_root).resolve(project.origin, suite_id, profile_id, test_id=None)` после проверки сохранённой привязки. `ResolvedSelection(kind="yaml")` содержит `profile`, `suite`, исходные `suite_bytes` и `test_id` для `run_web_suite`. Для `kind="beta"` передать `beta_suite` в `run_beta_check(suite=..., use_profile=True)`. У `w7-smoke` значение `beta_suite` равно `None`. `CatalogError` содержит безопасную причину отказа. В интерфейсе сейчас доступны привязка и просмотр. Запуск из интерфейса относится к TF-05.
- Целевой офлайн pytest с разрешённым Windows loopback вернул **217 passed, 2 skipped, exit 0**. Из корня workspace задать `PYTHONPATH=implementation/src`, использовать Python с extra `web-ui` и передать команде TF-03 те же 11 файлов плюс `implementation/tests/unit/test_web_ui_catalog.py`. Две проверки symlink пропущены из-за прав Windows. Отдельная проверка с Windows junction подтвердила отклонение каталога, перенаправленного за пределы workspace. Ruff прошёл для пяти изменённых файлов UI и его тестов. В `web_execution.py` обнаружены те же восемь замечаний, что до изменений.
- Штатный `python -B -m testforge.cli ui` прошёл HTTP smoke на `127.0.0.1:8766` с отдельной SQLite-базой. Подтверждены полный и одиночный выбор demo, отказ при подстановке пути, несовпадении origin и частичном выборе beta, сохранение обеих привязок после перезапуска. Chromium и Ask-Toby live не запускались.
- Ветка `master`, HEAD и локальный `origin/master` `f6c911605cb3401da05fdae6941e837a1050e064`. Удалённая ветка повторно не опрашивалась. Изменения локальные в `implementation/src/testforge/{web_ui_catalog.py,web_ui.py,web_ui_store.py,web_execution.py,templates/}`, двух UI-тестах, README пакета, roadmap, HANDOFF и MEMORY. Split layout сохранён.
- Следующий этап в отдельном чате — [TF-05](docs/superpowers/plans/2026-12-07-testforge-roadmap.md#tf-05--сериализованный-запуск-и-восстановление). Начать с теста двух конкурирующих POST на временной SQLite с подставным runner. Сохранять неизменяемый snapshot и artifact ID до открытия браузера.

### Результат TF-05

**TF-05 завершён 7 декабря 2026 года по критериям карточки, офлайн-проверкам и штатному HTTP smoke.** UI принимает `Run suite` или выбор одного YAML-теста через `Run selected test`. Для beta `w7-smoke` и `documents-markers` форма требует явного подтверждения одобренного окна записи и выделенного synthetic account. Существующий beta guard и account lock сохраняются.

- [WebRunWorker](implementation/src/testforge/web_ui_runner.py) разрешает выбор заново, сохраняет snapshot и SHA-256 исходных suite bytes, затем атомарно claim-ит один слот в SQLite. Один worker выполняет запуск. Ответ конкурирующему запросу — HTTP `409`. Terminal фиксируется только после возврата runner и проверки полного отчёта. Неверный, отсутствующий или неполный отчёт, а также исключение runner дают `interrupted`, не ложный `passed`.
- При startup старые `queued` и `running` получают `interrupted` с `process_interrupted`; automatic replay отсутствует. CLI bind-ит `127.0.0.1:8766` до recovery, поэтому второй штатный экземпляр не запускает recovery против активной SQLite. Статус UI обновляется вручную. Артефакты лежат в `runs/web/<run-id>/`.
- Fake TestClient и worker проверки подтвердили 303/409, snapshot и точные SHA-256, terminal после возврата runner, поведение при missing/truncated/incomplete reports и исключении, recovery queued/running без replay, а также beta `blocked` без account ID. Целевой pytest: **225 passed, 2 skipped, exit 0** (2 symlink checks skipped из-за Windows permissions), 7.69 s. Запущен из корня с `PYTHONPATH=implementation/src`, свежим `$tfTemp`, Windows loopback; охват — 12 модулей TF-04 плюс `implementation/tests/unit/test_web_ui_runner.py`.
- Штатный elevated HTTP smoke на `127.0.0.1:8766` использовал fake только вместо browser runner; браузер и Ask-Toby не запускались. Dashboard вернул 200, project/attachment/start — 303, второй активный POST — 409. Дубликат `python -B -m testforge.cli ui` завершился с exit 1 на bind до recovery; SQLite запись первого job осталась `running`. Fake release перевёл job в `passed`. После остановки только smoke subprocess при повторном startup второй job стал `interrupted` с `process_interrupted`; `agent-actions.jsonl` сохранился, replay count — 0. Временная база и артефакты smoke: `C:/Users/paradise/AppData/Local/Temp/testforge-tf05-cli-gzc6ltvs`.
- Ruff для `web_ui.py`, `web_ui_store.py`, `web_ui_runner.py`, `web_ui_catalog.py`, `test_web_ui_runner.py`, `test_web_ui_routes.py` завершился с exit 0. `python -B -m testforge.cli web suite validate fixtures/web/suites/demo-search.yml` нашёл 2 теста, exit 0. Независимое ревью `gpt-6.1-sol high` не выявило подтверждённых дефектов.
- Широкий unit-прогон: **671 passed, 60 failed, 2 skipped, exit 1**. Все 60 отказов — прежние split-layout сбои в `test_judge.py`, `test_rubric.py`, `test_run_verifier.py`, `test_scenarios.py`: отсутствуют fixtures по вычисленным путям. Это не сбой целевых TF-05 модулей.
- Ограничение согласованности: авария после создания каталога run через `mkdir`, но до SQLite commit, может оставить пустой каталог без записи. Worker до commit не запускается. Это ограниченное окно между файловой системой и SQLite; автоматическое восстановление каталога в TF-05 не добавлялось.
- Изменения локальные в split layout на `master`, база `f6c9116`; файлы не переносились и коммита нет. Результат TF-06 приведён ниже.

### Результат TF-06

**TF-06 реализован локально.** Целевой acceptance-набор прошёл: **106 passed, 3 skipped**. Тесты покрывают отчёт, историю, safe journal, ручной repeat и отказные пути. Три skip — проверки symlink, недоступные из-за прав Windows. Full unit suite остался красным: **701 passed, 60 failed, 3 skipped из 764, exit 1 за 69.56 s**. Все 60 отказов — известные split-layout fixture path failures: `test_judge.py` (41), `test_rubric.py` (3), `test_run_verifier.py` (6), `test_scenarios.py` (10). Это не зелёная общая проверка.

- Run detail показывает allowlisted report/history поля отдельно от safe journal; missing/corrupt report не считается завершённым результатом и не мешает generic terminal repeat. Repeat создаёт новый artifact ID/SQLite row и заново проверяет текущие attachment, origin, profile и политику через штатный POST/worker путь.
- YAML exact repeat разрешён только при совпадении SHA snapshot и текущих bytes, полученных одним `WebCatalog.resolve`; эти же bytes идут в worker без повторного чтения файла. Raw YAML не архивируется, поэтому exact версия недоступна после drift/удаления исходного файла. Current version требует явного выбора показанного digest. Если сохранённый `test_id` больше не существует, detail показывает SHA актуального whole suite и ссылку на штатный выбор теста; автоматического fallback/run нет. При недоступной привязке ссылка ведёт к выбору актуального suite в проекте.
- Fixed beta suites доступны только как current; suite SHA нет. Сохраняется подтверждение write window и аккаунта. Для failed/blocked/interrupted beta write repeat требует явной отметки, что оператор проверил состояние аккаунта. Автоматический replay не добавлен.
- Scoped AST/whitespace/secret scan для 7 изменённых файлов прошёл. Ruff отсутствует в окружении и не устанавливался. Независимый re-review закрыт. Браузерные и live Ask-Toby проверки не выполнялись; результат не означает deploy readiness.
- Текущий suite detail по ссылке выбора повторно разрешает набор и требует отдельного выбора теста/whole suite; он сам не закрепляет показанный на run detail digest в форме старта. Зафиксировать это ограничение для UX review.

**Историческая точка после TF-06:** следующий roadmap этап — [TF-07](docs/superpowers/plans/2026-12-07-testforge-roadmap.md#tf-07--ручной-вход-и-профиль-ask-toby). Известные split-layout fixture path failures и текущее состояние untracked `implementation/` остаются открытыми ограничениями и должны учитываться при продолжении. Предусловия TF-07 — mock login/preflight и актуальный runbook. По roadmap TF-07 охватывает ручной вход и readiness; разработка и первоначальная проверка локальные/mock. Live write, изменение guard и форма для credentials вне scope; live-проверки требуют согласованных условий.

### Результат TF-07

**TF-07 завершён локально/mock 7 декабря 2026 года.** Независимый review подтвердил соответствие scope и качество локальной реализации без findings. В прикреплённом фиксированном beta-наборе доступны Manual login и Check session; GET читает только локальное состояние. Действия требуют CSRF POST и актуальной совместимой beta-привязки. Ожидаемая identity и выделенный профиль берутся из доверенной конфигурации; credentials вводятся человеком только в браузере Ask-Toby. [Восстановление профиля](docs/ASK_TOBY_WEB_BETA.md#tf-07--восстановление-выделенного-профиля-через-локальный-ui).

- Internal modes `profile-login` / `profile-preflight` используют существующие `WebRunWorker`, executor и единственный SQLite slot наравне с suite. Конкурентный старт получает `409`. Проверка выполняется штатным `web_execution.run_beta_check`; beta guard, account lock и повторная проверка identity перед записью сохранены. Отдельная status page и история операций не маскируют их под suite и не предлагают обычный Repeat.
- Readiness показывает last known статус, allowlisted safe reason и время проверки: `unknown`, `expired/inactive`, `wrong-account`, `ready`. Результат привязан HMAC к доверенным origin, выделенному профилю и ожидаемой identity; случайный ключ остаётся только в памяти worker. После restart новый worker показывает `unknown` до новой явной проверки. Изменение конфигурации перед исполнением прерывает job до runner; queued/running после restart становятся `interrupted`, без replay. Raw identity, путь профиля, credentials и произвольный вывод не сохраняются в SQLite. Миграция схемы не требуется.
- Целевой offline UI/runner/repeat/catalog прогон из корня с `PYTHONPATH=implementation/src`, `-p no:cacheprovider` и новым уникальным `--basetemp`: **100 passed, 2 skipped, exit 0 за 6.91 s**. Проверены успешные login/preflight, безопасные отказы, CSRF/binding, общий slot в обе стороны, неизвестный outcome, recovery и смена конфигурации. Все 15 новых тестов прошли. Два skip — существующие ограничения symlink Windows.
- Свежий независимый полный `implementation/tests/unit`: **716 passed, 60 failed, 3 skipped, exit 1 за 75.14 s**. Новых отказов нет; все 60 совпали с известными split-layout fixture path failures: `test_judge.py` (41), `test_rubric.py` (3), `test_run_verifier.py` (6), `test_scenarios.py` (10). Общая проверка остаётся красной. Для Windows asyncio localhost socketpair требовалась узкая эскалация локальных mock/TestClient-тестов. Реальный браузер, CLI login/preflight и live Ask-Toby не запускались; live-приёмка и deploy readiness этим этапом не подтверждены.
- Изменения остаются локальными в текущем split layout. Untracked `implementation/` и перенос через Git остаются открытыми ограничениями. Git/index/branch и расположение пакета не менялись. Результат readiness может устареть; он не разрешает beta-запись. Для live по-прежнему нужны отдельное поручение и соответствующие согласованные условия.

Следующий отдельный milestone — [TF-08 — Граница доступа для наблюдения](docs/superpowers/plans/2026-12-07-testforge-roadmap.md#tf-08--граница-доступа-для-наблюдения). Начать только по новому поручению с локального синтетического fixture, где наблюдаемы разрешённые и отклонённые запросы. Scope — fail-closed policy одного browser context; определить покрытые каналы и статус `fixture-only` либо доказанную границу конкретной цели. Для live нужен доказуемый egress scope; одного page-level фильтра недостаточно. TF-08 в этой сессии не запускался.

Исторический Web UI-план остаётся источником деталей. W7, `web-regression`, открытый полный `documents-markers` и W8 учитываются по отдельным критериям ниже. Для живой приёмки нужны явный scope, допуски и отдельное поручение по соответствующей карточке. Актуальная запись ведётся в корневом HANDOFF.

## Историческая точка продолжения Web UI · 2026-12-04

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

### Историческое поручение на этап 1 Web UI

Начать строго с этапа 1 плана: проверить status, сохранить существующие правки; добавить optional `web-ui` extra и `testforge ui`; создать минимальный `create_app(data_dir=...)` и пустой dashboard; bind `127.0.0.1`, один worker, без autoreload. Gate этапа — offline FastAPI TestClient для root и проверка CLI без extra. Browser и Ask-Toby live для этого этапа не нужны. Не переходить к этапам 2–6 без отдельного поручения.

**Копируемый prompt:**

> Продолжи TestForge Web UI по утверждённому плану `implementation/docs/superpowers/plans/2026-12-04-testforge-web-ui.md`. Выполни только этап 1 после проверки `git status --short --branch`; сохрани все незакоммиченные и untracked изменения. Сначала прочитай `AGENTS.md`, `implementation/AGENTS.md`, `implementation/MEMORY.md` и этот handoff. Sol ведёт архитектурные решения и итоговую проверку; Luna (`gpt-6-luna`) выполняет рутинный код. Нужен `testforge ui` на loopback, один worker, без autoreload, пустой FastAPI/Jinja dashboard и offline TestClient/CLI parity checks. Browser/Ask-Toby live, beta write и следующие этапы не запускай. Ничего не удаляй.
