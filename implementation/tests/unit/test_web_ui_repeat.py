"""Manual replay routes create new runs from explicitly chosen suite versions."""

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from testforge.reporting import RunStore
from testforge.web_beta import BASE_URL
from testforge.web_ui import UI_ORIGIN, create_app
from testforge.web_ui_catalog import WebCatalog
from testforge.web_ui_runner import WebRunWorker
from testforge.web_ui_store import ProjectStore, RunSnapshot

_ROOT = Path(__file__).resolve().parents[3]
_SUITE = Path("fixtures/web/suites/demo-search.yml")
_PROFILE = Path("config/web/profiles/demo.yml")
_TEST_ID = "search-is-visible"


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    for relative in (_SUITE, _PROFILE):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((_ROOT / relative).read_bytes())
    return root


@pytest.fixture
def client(tmp_path, workspace):
    app = create_app(tmp_path / "ui-data", workspace_root=workspace)
    with TestClient(app, base_url=UI_ORIGIN) as test_client:
        yield test_client


class DeferredExecutor:
    """Keep the real worker's snapshot/SQLite path, without running a browser."""

    def __init__(self):
        self.jobs = []

    def submit(self, fn, *args, **kwargs):
        self.jobs.append((fn, args, kwargs))
        return None


def _client_post(client, route, **values):
    return client.post(
        route,
        data={"csrf_token": client.app.state.csrf_token, **values},
        headers={"Origin": UI_ORIGIN},
        follow_redirects=False,
    )


def _seed_run(tmp_path, workspace, *, status="failed", beta=False):
    data_dir = tmp_path / "ui-data"
    store = ProjectStore(data_dir)
    suite_id = "w7-smoke" if beta else "demo-search"
    profile_id = "ask-toby-beta" if beta else "demo"
    origin = BASE_URL if beta else "http://127.0.0.1:8765/start"
    project = store.create("Replay project", origin)
    store.attach(project.id, suite_id, profile_id)
    suite_bytes = None if beta else (workspace / _SUITE).read_bytes()
    snapshot = RunSnapshot(
        project,
        suite_id,
        "Ask-Toby W7 smoke" if beta else "Demo search",
        profile_id,
        None if beta else _TEST_ID,
        "beta" if beta else "yaml",
        None if beta else hashlib.sha256(suite_bytes).hexdigest(),
    )
    artifacts = RunStore(workspace / "runs/web")
    run_dir = store.claim_run(snapshot, artifacts.create_run)
    assert run_dir is not None
    assert store.start_run(run_dir.name)
    store.finish_run(run_dir.name, status, "fixture_reason")
    return data_dir, store, project, run_dir.name


def _defer_worker(client, data_dir, workspace):
    executor = DeferredExecutor()
    client.app.state.run_worker = WebRunWorker(
        ProjectStore(data_dir), workspace / "runs/web", executor
    )
    return executor


def _run_page(artifact_id):
    return f"/runs/{artifact_id}"


def _run_count(data_dir):
    with closing(sqlite3.connect(data_dir / "testforge.sqlite3")) as connection:
        return connection.execute("SELECT count(*) FROM runs").fetchone()[0]


def test_terminal_run_offers_repeat_without_readable_report(client, tmp_path, workspace):
    _, _, _, artifact_id = _seed_run(tmp_path, workspace, status="failed")

    page = client.get(_run_page(artifact_id))
    shown_hash = hashlib.sha256((workspace / _SUITE).read_bytes()).hexdigest()

    assert page.status_code == 200
    assert shown_hash in page.text
    assert 'name="mode"' in page.text
    assert "exact" in page.text and "current" in page.text


def test_exact_repeat_creates_new_row_from_resolved_bytes_without_rereading(
    client, tmp_path, workspace, monkeypatch
):
    data_dir, store, _, artifact_id = _seed_run(tmp_path, workspace, status="failed")
    suite_path = workspace / _SUITE
    original_bytes = suite_path.read_bytes()
    expected_hash = hashlib.sha256(original_bytes).hexdigest()
    executor = _defer_worker(client, data_dir, workspace)

    detail = client.get(_run_page(artifact_id))
    assert detail.status_code == 200
    resolve = WebCatalog.resolve
    changed_bytes = original_bytes.replace(b"Search", b"Lookup")
    assert changed_bytes != original_bytes

    def resolve_then_change_catalog(catalog, *args, **kwargs):
        selection = resolve(catalog, *args, **kwargs)
        suite_path.write_bytes(changed_bytes)
        return selection

    monkeypatch.setattr(WebCatalog, "resolve", resolve_then_change_catalog)
    response = _client_post(
        client,
        f"/runs/{artifact_id}/repeat",
        mode="exact",
        suite_sha256=expected_hash,
    )

    assert response.status_code == 303
    new_id = response.headers["location"].rsplit("/", 1)[-1]
    assert new_id != artifact_id
    new_run = store.get_run(new_id)
    assert new_run is not None
    assert new_run.snapshot.test_id == _TEST_ID
    assert new_run.snapshot.suite_sha256 == expected_hash
    assert len(executor.jobs) == 1
    selection = executor.jobs[0][1][1]
    assert selection.suite_bytes == original_bytes


def test_repeat_rejects_stale_hash_and_requires_explicit_current_choice(
    client, tmp_path, workspace
):
    data_dir, store, _, artifact_id = _seed_run(tmp_path, workspace, status="failed")
    old_bytes = (workspace / _SUITE).read_bytes()
    old_hash = hashlib.sha256(old_bytes).hexdigest()
    updated_bytes = old_bytes.replace(b"Search", b"Lookup")
    assert updated_bytes != old_bytes
    (workspace / _SUITE).write_bytes(updated_bytes)
    current_hash = hashlib.sha256(updated_bytes).hexdigest()
    _defer_worker(client, data_dir, workspace)

    page = client.get(_run_page(artifact_id))
    assert page.status_code == 200
    assert current_hash in page.text

    exact = _client_post(
        client,
        f"/runs/{artifact_id}/repeat",
        mode="exact",
        suite_sha256=old_hash,
    )
    stale_current = _client_post(
        client,
        f"/runs/{artifact_id}/repeat",
        mode="current",
        suite_sha256=old_hash,
    )
    assert exact.status_code == 409
    assert stale_current.status_code == 409
    assert _run_count(data_dir) == 1

    current = _client_post(
        client,
        f"/runs/{artifact_id}/repeat",
        mode="current",
        suite_sha256=current_hash,
    )
    assert current.status_code == 303
    new_id = current.headers["location"].rsplit("/", 1)[-1]
    new_run = store.get_run(new_id)
    assert new_run is not None
    assert new_run.snapshot.suite_sha256 == current_hash


def test_repeat_is_blocked_by_active_slot_and_post_guards(
    client, tmp_path, workspace
):
    data_dir, store, _, artifact_id = _seed_run(tmp_path, workspace, status="failed")
    initial_count = 1

    active = store.claim_run(
        store.get_run(artifact_id).snapshot,
        RunStore(workspace / "runs/web").create_run,
    )
    assert active is not None
    assert store.start_run(active.name)

    route = f"/runs/{artifact_id}/repeat"
    blocked = _client_post(
        client,
        route,
        mode="exact",
        suite_sha256=store.get_run(artifact_id).snapshot.suite_sha256,
    )
    no_csrf = client.post(
        route,
        data={"mode": "exact"},
        headers={"Origin": UI_ORIGIN},
        follow_redirects=False,
    )
    wrong_origin = client.post(
        route,
        data={"csrf_token": client.app.state.csrf_token, "mode": "exact"},
        headers={"Origin": "http://attacker.test"},
        follow_redirects=False,
    )

    assert blocked.status_code == 409
    assert no_csrf.status_code == 403
    assert wrong_origin.status_code == 403
    assert _run_count(data_dir) == initial_count + 1


def test_repeat_after_suite_detachment_does_not_create_run(client, tmp_path, workspace):
    data_dir, _, project, artifact_id = _seed_run(tmp_path, workspace, status="failed")
    with closing(sqlite3.connect(data_dir / "testforge.sqlite3")) as connection:
        connection.execute("DELETE FROM attachments WHERE suite_id = 'demo-search'")
        connection.commit()

    response = _client_post(
        client,
        f"/runs/{artifact_id}/repeat",
        mode="current",
        suite_sha256="0" * 64,
    )

    assert response.status_code == 409
    assert "no longer attached" in response.text
    assert f"/projects/{project.id}" in response.text
    assert _run_count(data_dir) == 1


def test_missing_saved_test_offers_current_suite_without_replaying_it(
    client, tmp_path, workspace
):
    data_dir, _, project, artifact_id = _seed_run(tmp_path, workspace, status="failed")
    suite_path = workspace / _SUITE
    updated_bytes = suite_path.read_bytes().replace(b"search-is-visible", b"search-field-visible")
    assert updated_bytes != suite_path.read_bytes()
    suite_path.write_bytes(updated_bytes)
    current_hash = hashlib.sha256(updated_bytes).hexdigest()

    detail = client.get(_run_page(artifact_id))

    assert detail.status_code == 200
    assert "saved test is no longer available" in detail.text.lower()
    assert current_hash in detail.text
    assert f"/projects/{project.id}/suites/demo-search/demo" in detail.text
    assert f'action="/runs/{artifact_id}/repeat"' not in detail.text

    response = _client_post(
        client,
        f"/runs/{artifact_id}/repeat",
        mode="current",
        suite_sha256=current_hash,
    )
    assert response.status_code == 409
    assert f"/projects/{project.id}/suites/demo-search/demo" in response.text
    assert _run_count(data_dir) == 1


@pytest.mark.parametrize("status", ["failed", "blocked", "interrupted"])
def test_beta_repeat_is_current_only_and_requires_state_check_after_write_outcome(
    client, tmp_path, workspace, status
):
    data_dir, store, _, artifact_id = _seed_run(
        tmp_path, workspace, status=status, beta=True
    )
    executor = _defer_worker(client, data_dir, workspace)
    detail = client.get(_run_page(artifact_id))

    assert detail.status_code == 200
    assert "current" in detail.text
    assert 'name="suite_sha256"' not in detail.text
    assert "state_checked" in detail.text

    route = f"/runs/{artifact_id}/repeat"
    without_check = _client_post(
        client,
        route,
        mode="current",
        write_confirmation="yes",
    )
    assert without_check.status_code == 422
    assert _run_count(data_dir) == 1

    confirmed = _client_post(
        client,
        route,
        mode="current",
        write_confirmation="yes",
        state_checked="yes",
    )
    assert confirmed.status_code == 303
    new_id = confirmed.headers["location"].rsplit("/", 1)[-1]
    new_run = store.get_run(new_id)
    assert new_run is not None
    assert new_run.snapshot.suite_sha256 is None
    assert new_run.snapshot.mode == "beta"
    assert len(executor.jobs) == 1
