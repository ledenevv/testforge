# TestForge

E2E testing framework for [ask-toby](https://github.com/LedenevS/ask-toby) Telegram bot.

**TestForge** validates ask-toby's multi-tier LLM pipeline (vision extraction → LOINC normalization → distillation → interpretation) through black-box Telegram Bot API testing. Includes schema validation, compliance checks (disclaimer, forbidden phrases), LLM-as-judge quality scoring (Russian language), cost tracking, and performance metrics.

---

## Features

- **Dual-mode testing:**
  - **Mock mode** — in-memory bot with canned responses (no staging bot needed)
  - **Real mode** — tests against deployed ask-toby bot via Telegram Bot API
- **Multi-layer validation:**
  - Schema validation (Pydantic)
  - Compliance checks (disclaimer, forbidden medical phrases)
  - LLM-as-judge quality scoring (Claude Sonnet 4)
  - Cost tracking (tokens/$ per pipeline stage)
  - Performance metrics (latency, E2E duration)
- **Baseline & regression detection** — compares runs to baseline, generates alerts
- **Synthetic test data** — realistic Russian lab reports (5 PDFs included)
- **Scenarios as code** — YAML-based test scenarios with expected outcomes
- **CI/CD ready** — GitHub Actions workflow (on-demand)

---

## Local Web quick start

Run these PowerShell commands from the workspace root, the directory containing both `implementation/` and `fixtures/web/`. Use Python 3.12 or later. In a new Python environment, install the package and its base dependencies with `python -m pip install -e ./implementation`.

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'implementation/src'
python -B -c "import testforge; print(testforge.__file__)"
if ($LASTEXITCODE -ne 0) { throw 'TestForge import failed' }
python -B -m testforge.cli web --help
if ($LASTEXITCODE -ne 0) { throw 'Web CLI failed' }
python -B -m testforge.cli web suite validate fixtures/web/suites/demo-search.yml
if ($LASTEXITCODE -ne 0) { throw 'Demo suite validation failed' }
```

The import path ends in `implementation\src\testforge\__init__.py`. The final command prints `Valid suite demo-search: Search page smoke (2 tests)`. These commands work offline with the base dependencies and require no API keys.

The demo profile is `config/web/profiles/demo.yml` and points to `http://127.0.0.1:8765`. Its HTML fixture is `fixtures/web/demo/index.html`. Running a browser suite also requires the `web` extra and Chromium for the installed Playwright version.

```powershell
python -m pip install -e './implementation[web]'
python -m playwright install chromium
```

### Local dashboard

Run from the workspace root with the same Python environment.

```powershell
python -m pip install -e './implementation[web-ui]'
testforge ui
```

Open `http://127.0.0.1:8766/`. The command runs one local server worker. The dashboard opens without Chromium or a connection to Ask-Toby. Press `Ctrl+C` to stop the server. If the `testforge` executable is outside `PATH`, start it with `python -B -m testforge.cli ui`.

Add a project from the dashboard by entering a name and an HTTP(S) URL. For the demo, use `http://127.0.0.1:8765/`. Open the project card to view its origin and starting path or rename it. Registering a project only saves its details locally and makes no requests to the URL. Projects survive a restart and are stored on Windows in `%LOCALAPPDATA%\TestForge\ui\testforge.sqlite3`.

On the demo project card, attach `demo-search` with the `demo` profile. Open the attachment to preview the full suite or one test. The catalog reads YAML suites from `fixtures/web/suites` and profiles from `config/web/profiles` under the workspace root. Each file name must match its YAML `id`. The profile must match the project's scheme, host, and effective port when you attach or open the suite. Attachments are stored in the same SQLite database as projects.

For `https://beta.asktoby.pro`, the catalog offers the `ask-toby-beta` profile and the fixed `w7-smoke`, `documents-markers`, and `web-regression` suites. The preview shows each fixed suite as a whole. Attaching or previewing a suite requires no browser, session, or network connection to the target.

To execute a preview, click **Run suite**. For a YAML suite, choose one test in the preview selector and click **Run selected test** to run only that test. The browser run needs the `web` extra and installed Chromium; the dashboard itself does not. Beta `w7-smoke` and `documents-markers` can write to the target. Before either run, approve the write window and use the dedicated synthetic account, then check the confirmation box. The app rejects the run without that explicit confirmation. `web-regression` does not require the write-window confirmation. Existing beta account and browser guards still apply.

The dashboard submits one run at a time. If another run is queued or running, the new request returns HTTP `409`; wait for the active run to finish, then submit again. The run page shows `queued`, `running`, `passed`, `failed`, `blocked`, or `interrupted`. Refresh the page manually to see status changes. Artifacts are stored under `runs/web/<run-id>/` in the workspace. On dashboard startup, queued or running records from the previous process become `interrupted`; TestForge does not replay them. Start a new run explicitly if needed.

The CLI reserves `127.0.0.1:8766` before startup recovery. A second `testforge ui` process cannot bind that port and therefore does not mark the active process's SQLite run as interrupted.

### Offline baseline tests

From the same directory and PowerShell session, run the suite loader and action journal tests.

```powershell
$tfTemp = Join-Path ([System.IO.Path]::GetTempPath()) ('testforge-tf00-' + [guid]::NewGuid().ToString('N'))
python -B -m pytest -q -c implementation/pyproject.toml -p no:cacheprovider --basetemp $tfTemp implementation/tests/unit/test_web_suites.py implementation/tests/unit/test_agent_actions.py
if ($LASTEXITCODE -ne 0) { throw 'TestForge baseline tests failed' }
```

### Telegram CLI status

Telegram `plan`, `run`, `verify`, `report`, and `baseline-reset` are placeholders. `run --mode mock` prints `Command not implemented yet` and exits with code 0 without running the scenario or creating artifacts. Use the Python executor for existing mock scenarios. The [roadmap](../docs/superpowers/plans/2026-12-07-testforge-roadmap.md#tf-23--отдельный-telegram-mock-cli) tracks the Telegram mock CLI separately.

### Agent action journal

Web commands `testforge web run` and `testforge web --target beta` write `agent-actions.jsonl` beside their other run artifacts. In this checkout, Telegram journaling is available through the Python entry point `await RunStore(...).run_scenario(executor, scenario)`. The Telegram CLI command `testforge run` is still a stub and does not create a journal. Each journal records start and terminal events with allowlisted metadata. It never includes tool arguments or captured page content. Direct Codex interactions outside TestForge do not generate journal entries.

On Windows, inspect a web run with:

```powershell
Get-Content 'runs/web/<run-id>/agent-actions.jsonl' | ForEach-Object { $_ | ConvertFrom-Json } | Format-Table sequence, test_id, step, action_type, status, duration_ms, error_code
```

---

## Project Structure

```
testforge/
├── config/examples/          # Example configs (mock-bot, staging-bot)
├── docs/                     # Documentation & ADRs
├── fixtures/
│   ├── documents/            # 5 synthetic Russian lab reports (PDFs)
│   ├── expectations/         # Validation templates (YAML)
│   ├── scenarios/            # Test scenarios (YAML)
│   ├── rubrics/              # LLM-judge rubrics
│   └── mock_responses/       # Canned bot responses (mock mode)
├── src/testforge/            # Main package
│   ├── agents/               # Scenario Designer, Executor, Verifier
│   ├── providers/            # LLM providers (Anthropic, OpenAI, Mock)
│   ├── telegram/             # MockBot, RealBot, parser
│   ├── validation/           # Schema, compliance, LLM-judge, cost, perf
│   ├── baseline/             # Baseline manager
│   ├── reporting/            # HTML/JSON report generators
│   └── utils/                # Logging, retry, cost tracking
├── tests/                    # Unit & integration tests
└── runs/                     # Generated at runtime (git-ignored)
```

---

## CLI Commands

| Command | Description |
|---------|-------------|
| `testforge init` | Scaffold new config file |
| `testforge config validate` | Validate config YAML |
| `testforge plan` | Scenario planning placeholder |
| `testforge run` | Telegram execution placeholder |
| `testforge verify` | Run verification placeholder |
| `testforge report` | Report generation placeholder |
| `testforge baseline-reset` | Baseline reset placeholder |

---

## Testing Modes

### Mock Mode (Default)

No staging bot needed. Uses in-memory `MockTelegramBot` with canned responses from `fixtures/mock_responses/`.

**Use for:**
- TestForge development
- Scenario authoring
- Quick validation (< 10s per scenario)

Run mock scenarios through `RunStore.run_scenario(ScenarioExecutor(bot), scenario)` with a `MockTelegramBot` instance.

### Real Mode

Tests against the staging ask-toby bot. TestForge sends messages from a dedicated Telegram test account over MTProto (ADR-006), because the Bot API cannot carry a conversation with a bot.

The guarded Telegram entry point is `RunStore.run_scenario(ScenarioExecutor(bot), scenario)`. Connect `TelegramUserBot` with `await bot.start()` before the call and close it with `await bot.close()` after. `ScenarioExecutor` checks that the authenticated numeric MTProto user ID matches `TESTFORGE_TG_USER_ID`, then reserves the associated canonical Ask-Toby ID from `TESTFORGE_TG_ACCOUNT_ID` for the run. The current `testforge run` CLI is still a stub and does not exercise this guarded path.

**Requires:**
- `TESTFORGE_TG_API_ID` and `TESTFORGE_TG_API_HASH` (from https://my.telegram.org)
- `TESTFORGE_TG_SESSION` (create once with `python scripts/telegram_login.py`)
- `TESTFORGE_TG_BOT` (username of the staging bot)
- `TESTFORGE_TG_ACCOUNT_ID` (canonical Ask-Toby internal ID for this Telegram account)
- `TESTFORGE_TG_USER_ID` (verified numeric MTProto ID of that same Telegram account)

The two IDs name different identity systems and must both identify the same configured test account. TestForge reserves the canonical account ID with a per-user OS lock under `%LOCALAPPDATA%\TestForge\account-locks` on Windows or the user state directory on other systems. This prevents overlapping runs for that account across processes and checkouts on the same host and OS user. Different account IDs can run independently. Keep the existing phone/session credentials unchanged.

For the beta web runner, `E2E_EXPECTED_ACCOUNT_ID` remains the canonical Ask-Toby internal ID used to verify the web session.

**Use for:**
- E2E validation before production deploy
- Baseline establishment
- Regression detection

```python
import asyncio

from testforge.executor.scenario_executor import ScenarioExecutor
from testforge.reporting.run_store import RunStore
from testforge.scenarios.loader import load_scenario
from testforge.telegram.user_bot import TelegramUserBot


async def main():
    bot = TelegramUserBot.from_env()
    await bot.start()
    try:
        await RunStore().run_scenario(
            ScenarioExecutor(bot), load_scenario("fixtures/scenarios/single_upload.yml")
        )
    finally:
        await bot.close()


asyncio.run(main())
```

---

## Cost Budget

**Phase 0 (2 scenarios):**
- Onboarding + single upload: **$0.133**
- Batch upload (3 docs): **$0.326**
- **Total: $0.459** (within $0.50 budget)

**LLM-as-judge:** Claude Sonnet 4, ~$0.023-0.036 per scenario (10% of total).

All LLM calls are logged with model, tokens, cost. See `runs/<id>/cost.json` for breakdown.

---

## Baseline & Regression Detection

**First run:**
```bash
testforge run --scenario single_upload.yml --mode mock
# ✓ Baseline established: runs/baseline.yml
```

**Subsequent runs:**
```bash
testforge run --scenario single_upload.yml --mode mock
# Compares to baseline
# If regression: generates runs/<id>/ALERT.txt
# Exit code: 0 (pass but logged)
```

**Regression thresholds:**
- Cost: +20% → warn
- Latency: +30% → warn
- LLM-judge overall: -1.0 → warn
- Critical dimensions (medical_appropriateness <8.0, disclaimer <9.0) → **alert**

---

## CI Integration (GitHub Actions)

Workflow file: `.github/workflows/testforge.yml`

**Trigger:** Manual (`workflow_dispatch`)

**Run:**
1. Go to **Actions** → **TestForge E2E**
2. Click **Run workflow**
3. Select scenario: `single_upload`, `batch_upload`, or `all`
4. Select mode: `mock` or `real`
5. Wait for completion
6. Download artifacts: `report.html`, `ALERT.txt` (if regression)

---

## Documentation

- **[Ask Toby web beta runbook](docs/ASK_TOBY_WEB_BETA.md)** — browser scenario covering upload, review, and chat on staging
- **[GETTING_STARTED.md](docs/GETTING_STARTED.md)** — detailed installation & first test
- **[SCENARIO_AUTHORING.md](docs/SCENARIO_AUTHORING.md)** — how to write scenarios
- **[ADDING_FIXTURES.md](docs/ADDING_FIXTURES.md)** — how to generate synthetic lab reports
- **[ADRs](docs/adr/)** — architectural decision records

---

## Development

### Install dev dependencies

```bash
pip install -e ".[dev]"
```

### Run tests

```bash
pytest tests/
```

### Lint & type-check

```bash
ruff check src tests
ruff format src tests
mypy src
```

### Add new scenario

1. Create YAML file in `fixtures/scenarios/`
2. Reference fixtures from `fixtures/documents/`
3. Define expectations in `fixtures/expectations/`
4. Validate: `testforge plan --scenarios fixtures/scenarios/<new>.yml`

---

## Phase 0 Status

**Current:** M1 complete (project setup)  
**Next:** M2-M11 (config, LLM providers, mock bot, executor, verifier, LLM-judge, baseline, CI)  
**Timeline:** 3 weeks (comfortable pace, 60-70h)

See **[TESTFORGE_EXECUTION_PLAN.md](TESTFORGE_EXECUTION_PLAN.md)** for full roadmap.

---

## Contributing

**Rules:**
- No changes to [ask-toby](https://github.com/LedenevS/ask-toby) repo
- TestForge is external black-box testing tool
- All tests run against deployed bot (or mock)

**Before submitting PR:**
```bash
ruff check src tests
ruff format --check src tests
mypy src
pytest tests/
```

---

## License

MIT — see [LICENSE](LICENSE)

---

## Support

- **Issues:** [GitHub Issues](https://github.com/<your-username>/testforge/issues)
- **Discussions:** [GitHub Discussions](https://github.com/<your-username>/testforge/discussions)
- **ask-toby:** [LedenevS/ask-toby](https://github.com/LedenevS/ask-toby)

---

**Built for ask-toby by Winston 🏗️**
