"""Offline tests for the local web UI boundary."""

import re
import socket
import sqlite3

import pytest

pytest.importorskip("fastapi.testclient")
pytest.importorskip("python_multipart")

from fastapi.testclient import TestClient
from testforge.web_ui import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "ui-data")
    app.post("/_test/mutate")(lambda: {"saved": True})
    return TestClient(app, base_url="http://127.0.0.1:8766")


def test_dashboard_is_available_without_creating_data_directory(client, tmp_path):
    response = client.get("/")

    assert response.status_code == 200
    assert "TestForge" in response.text
    assert "No projects yet" in response.text
    assert not (tmp_path / "ui-data").exists()


def test_dashboard_accepts_head(client):
    response = client.head("/")

    assert response.status_code == 200


@pytest.mark.parametrize("host", ["localhost:8766", "127.0.0.1:9999", "example.test"])
def test_dashboard_rejects_noncanonical_host(client, host):
    response = client.get("/", headers={"host": host})

    assert response.status_code == 400


def test_dashboard_rejects_methods_other_than_get_head_and_post(client):
    response = client.put("/")

    assert response.status_code == 405


def test_api_documentation_endpoints_are_disabled(client):
    response = client.get("/docs")

    assert response.status_code == 404


def test_post_requires_same_origin(client):
    token = client.app.state.csrf_token

    response = client.post(
        "/_test/mutate",
        data={"csrf_token": token},
        headers={"Origin": "http://attacker.test"},
    )

    assert response.status_code == 403


def test_post_requires_csrf_token(client):
    response = client.post(
        "/_test/mutate",
        headers={"Origin": "http://127.0.0.1:8766"},
    )

    assert response.status_code == 403


def test_post_accepts_same_origin_and_app_token(client):
    token = client.app.state.csrf_token

    response = client.post(
        "/_test/mutate",
        data={"csrf_token": token},
        headers={"Origin": "http://127.0.0.1:8766"},
    )

    assert response.status_code == 200
    assert response.json() == {"saved": True}


def test_post_rejects_non_ascii_csrf_token(client):
    response = client.post(
        "/_test/mutate",
        data={"csrf_token": "attacker-ß"},
        headers={"Origin": "http://127.0.0.1:8766"},
    )

    assert response.status_code == 403


def project_form_data(client, **values):
    response = client.get("/projects/new")
    assert response.status_code == 200
    token = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert token is not None
    return {"csrf_token": token.group(1), "name": "Demo", "url": "http://demo.test/", **values}


def test_empty_dashboard_links_to_add_project_form_without_writes(client, tmp_path):
    dashboard = client.get("/")
    assert 'href="http://127.0.0.1:8766/projects/new"' in dashboard.text

    form = client.get("/projects/new")

    assert form.status_code == 200
    assert 'name="name"' in form.text
    assert 'name="url"' in form.text
    assert 'name="csrf_token"' in form.text
    assert not (tmp_path / "ui-data").exists()


def test_create_and_rename_project_survive_restart_without_network(client, tmp_path, monkeypatch):
    def forbid_network(*args, **kwargs):
        raise AssertionError("Project registration must not access the target network")

    monkeypatch.setattr(socket, "getaddrinfo", forbid_network)
    monkeypatch.setattr(socket, "create_connection", forbid_network)
    data = project_form_data(client, name="  Demo project  ", url="HTTPS://EXAMPLE.test:443/start")

    created = client.post(
        "/projects",
        data=data,
        headers={"Origin": "http://127.0.0.1:8766"},
        follow_redirects=False,
    )

    assert created.status_code == 303
    location = created.headers["location"]
    restarted = TestClient(create_app(tmp_path / "ui-data"), base_url="http://127.0.0.1:8766")
    assert "Demo project" in restarted.get("/").text
    detail = restarted.get(location)
    assert detail.status_code == 200
    assert "https://example.test" in detail.text
    assert "/start" in detail.text
    token = re.search(r'name="csrf_token" value="([^"]+)"', detail.text)
    assert token is not None
    renamed = restarted.post(
        f"{location}/rename",
        data={"name": "Renamed", "csrf_token": token.group(1)},
        headers={"Origin": "http://127.0.0.1:8766"},
        follow_redirects=False,
    )
    assert renamed.status_code == 303
    assert renamed.headers["location"] == location
    final = TestClient(create_app(tmp_path / "ui-data"), base_url="http://127.0.0.1:8766")
    assert "Renamed" in final.get(location).text
    assert "Demo project" not in final.get("/").text
    assert sorted(path.name for path in (tmp_path / "ui-data").iterdir()) == ["testforge.sqlite3"]
    with sqlite3.connect(tmp_path / "ui-data" / "testforge.sqlite3") as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    assert tables == [("products",)]


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.test/start",
        "https:///start",
        "https://",
        "https://:443/start",
        "https://example.test:/",
        "https://example.test:bad/",
        "https://example.test:65536/",
        "https://[::1/start",
        "https://user:private@example.test/",
        "https://@example.test/",
        "https://example.test/?",
        "https://example.test/#",
        "https://example.test/?secret=private",
        "https://example.test/#private",
        "https://example.test\\@other.test/",
        " https://example.test/",
        "https://example.test/with space",
        "https://exam\nple.test/",
    ],
)
def test_create_rejects_unsafe_urls_without_writes_or_echoing_input(client, tmp_path, url):
    data = project_form_data(client, url=url)

    response = client.post(
        "/projects",
        data=data,
        headers={"Origin": "http://127.0.0.1:8766"},
    )

    assert response.status_code == 422
    assert "private" not in response.text
    assert not (tmp_path / "ui-data").exists()


@pytest.mark.parametrize("name", ["", "   "])
def test_create_rejects_empty_names_without_writes(client, tmp_path, name):
    response = client.post(
        "/projects",
        data=project_form_data(client, name=name),
        headers={"Origin": "http://127.0.0.1:8766"},
    )

    assert response.status_code == 422
    assert not (tmp_path / "ui-data").exists()


def test_project_name_and_url_are_escaped_text(client):
    created = client.post(
        "/projects",
        data=project_form_data(
            client,
            name="<script>alert('name')</script>",
            url='https://example.test/<img/src=x/onerror="alert(1)">',
        ),
        headers={"Origin": "http://127.0.0.1:8766"},
        follow_redirects=False,
    )

    assert created.status_code == 303
    for path in ["/", created.headers["location"]]:
        page = client.get(path).text
        assert "<script>" not in page
        assert "&lt;script&gt;" in page
        assert "<img" not in page
        assert "&lt;img" in page
        assert 'href="https://example.test' not in page


@pytest.mark.parametrize("path", ["/projects/123", "/projects/999999999999999999999999999999999"])
def test_unknown_project_returns_404_for_view_and_rename(client, tmp_path, path):
    assert client.get(path).status_code == 404
    response = client.post(
        f"{path}/rename",
        data={"csrf_token": client.app.state.csrf_token, "name": "New"},
        headers={"Origin": "http://127.0.0.1:8766"},
    )
    assert response.status_code == 404
    assert not (tmp_path / "ui-data").exists()


@pytest.mark.parametrize(
    "csrf, origin", [(False, "http://127.0.0.1:8766"), (True, "http://attacker.test")]
)
def test_real_project_mutations_require_csrf_and_same_origin(client, tmp_path, csrf, origin):
    data = {"name": "Changed", "url": "http://demo.test/"}
    if csrf:
        data["csrf_token"] = client.app.state.csrf_token
    response = client.post("/projects", data=data, headers={"Origin": origin})
    assert response.status_code == 403
    assert not (tmp_path / "ui-data").exists()

    created = client.post(
        "/projects",
        data=project_form_data(client),
        headers={"Origin": "http://127.0.0.1:8766"},
        follow_redirects=False,
    )
    assert created.status_code == 303
    location = created.headers["location"]
    response = client.post(f"{location}/rename", data=data, headers={"Origin": origin})
    assert response.status_code == 403
    assert "Demo" in client.get(location).text


def test_existing_database_without_products_is_read_only_until_valid_create(client, tmp_path):
    data_dir = tmp_path / "ui-data"
    data_dir.mkdir()
    database = data_dir / "testforge.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE retained (value TEXT)")
        connection.execute("INSERT INTO retained VALUES ('keep')")
    original = database.read_bytes()

    assert client.get("/").status_code == 200
    assert client.get("/projects/1").status_code == 404
    assert database.read_bytes() == original
    created = client.post(
        "/projects",
        data=project_form_data(client),
        headers={"Origin": "http://127.0.0.1:8766"},
        follow_redirects=False,
    )
    assert created.status_code == 303
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT value FROM retained").fetchall() == [("keep",)]


@pytest.mark.parametrize(
    "url, origin, start_path",
    [
        ("http://LOCALHOST:80", "http://localhost", "/"),
        ("https://Example.test:8443/a%2Fb", "https://example.test:8443", "/a%2Fb"),
        ("http://[::1]:80/start", "http://[::1]", "/start"),
        ("https://[::1]:9443/start", "https://[::1]:9443", "/start"),
        ("https://пример.рф/start", "https://xn--e1afmkfd.xn--p1ai", "/start"),
    ],
)
def test_project_stores_canonical_origin_and_original_start_path(
    client, tmp_path, url, origin, start_path
):
    created = client.post(
        "/projects",
        data=project_form_data(client, url=url),
        headers={"Origin": "http://127.0.0.1:8766"},
        follow_redirects=False,
    )
    assert created.status_code == 303
    with sqlite3.connect(tmp_path / "ui-data" / "testforge.sqlite3") as connection:
        assert connection.execute("SELECT origin, start_path FROM products").fetchall() == [
            (origin, start_path)
        ]


def test_invalid_rename_preserves_project_and_id(client):
    created = client.post(
        "/projects",
        data=project_form_data(client),
        headers={"Origin": "http://127.0.0.1:8766"},
        follow_redirects=False,
    )
    assert created.status_code == 303
    location = created.headers["location"]
    response = client.post(
        f"{location}/rename",
        data={"name": "  ", "csrf_token": client.app.state.csrf_token},
        headers={"Origin": "http://127.0.0.1:8766"},
    )
    assert response.status_code == 422
    assert "Demo" in client.get(location).text


@pytest.fixture
def catalog_client(tmp_path):
    root = tmp_path / "workspace"
    suites = root / "fixtures/web/suites"
    profiles = root / "config/web/profiles"
    suites.mkdir(parents=True)
    profiles.mkdir(parents=True)
    from pathlib import Path

    (suites / "demo-search.yml").write_bytes(
        Path("fixtures/web/suites/demo-search.yml").read_bytes()
    )
    (profiles / "demo.yml").write_bytes(Path("config/web/profiles/demo.yml").read_bytes())
    app = create_app(tmp_path / "ui-data", workspace_root=root)
    return TestClient(app, base_url="http://127.0.0.1:8766")


def catalog_post(client, path, **values):
    return client.post(
        path,
        data={"csrf_token": client.app.state.csrf_token, **values},
        headers={"Origin": "http://127.0.0.1:8766"},
        follow_redirects=False,
    )


def test_catalog_attachment_restart_selection_and_no_execution(
    catalog_client, tmp_path, monkeypatch
):
    from testforge import web_execution

    def forbidden(*args, **kwargs):
        raise AssertionError("Catalog must not run or contact the target")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(web_execution, "run_web_suite", forbidden)
    monkeypatch.setattr(web_execution, "run_beta_check", forbidden)
    created = catalog_post(
        catalog_client, "/projects", name="Demo", url="http://127.0.0.1:8765/start"
    )
    location = created.headers["location"]
    before = (tmp_path / "ui-data/testforge.sqlite3").read_bytes()
    page = catalog_client.get(location)
    assert "Search page smoke" in page.text
    assert "unknown" in page.text
    assert (tmp_path / "ui-data/testforge.sqlite3").read_bytes() == before
    detail = f"{location}/suites/demo-search/demo"
    assert catalog_client.get(detail).status_code == 404
    for _ in range(2):
        attached = catalog_post(
            catalog_client, f"{location}/attachments", suite_id="demo-search", profile_id="demo"
        )
        assert attached.status_code == 303
        assert attached.headers["location"] == detail
    restarted = TestClient(
        create_app(tmp_path / "ui-data", workspace_root=tmp_path / "workspace"),
        base_url="http://127.0.0.1:8766",
    )
    page = restarted.get(location)
    assert page.text.count('href="' + detail + '"') == 1
    selected = restarted.get(detail, params={"test_id": "search-is-visible"})
    assert selected.status_code == 200
    assert "Search field is visible" in selected.text
    assert "Search returns the matching result" not in selected.text
    assert "assert_visible" in selected.text
    all_tests = restarted.get(detail)
    assert "Search returns the matching result" in all_tests.text
    assert f'action="{detail}/runs"' in all_tests.text
    assert "value: TestForge" not in all_tests.text
    assert str(tmp_path) not in all_tests.text
    assert restarted.get(detail, params={"test_id": "unknown-private"}).status_code == 422
    profile = tmp_path / "workspace/config/web/profiles/demo.yml"
    profile.write_text(profile.read_text().replace("127.0.0.1:8765", "other.test"))
    stale = restarted.get(detail)
    assert stale.status_code == 422
    assert "origin" in stale.text
    assert "other.test" not in stale.text


@pytest.mark.parametrize(
    "suite,profile",
    [
        ("unknown-private", "demo"),
        ("../demo-search", "demo"),
        ("demo-search", "../demo"),
        ("demo-search", "unknown-private"),
    ],
)
def test_attachment_rejects_bad_ids_without_storage_change(
    catalog_client, tmp_path, suite, profile
):
    created = catalog_post(catalog_client, "/projects", name="Demo", url="http://127.0.0.1:8765")
    location = created.headers["location"]
    database = tmp_path / "ui-data/testforge.sqlite3"
    before = database.read_bytes()
    response = catalog_post(
        catalog_client, f"{location}/attachments", suite_id=suite, profile_id=profile
    )
    assert response.status_code == 422
    assert "unknown-private" not in response.text
    assert database.read_bytes() == before


def test_attachment_origin_yaml_failure_and_csrf_are_safe(catalog_client, tmp_path):
    created = catalog_post(catalog_client, "/projects", name="Other", url="https://other.test")
    location = created.headers["location"]
    response = catalog_post(
        catalog_client, f"{location}/attachments", suite_id="demo-search", profile_id="demo"
    )
    assert response.status_code == 422
    assert "origin" in response.text
    response = catalog_client.post(
        f"{location}/attachments",
        data={"suite_id": "demo-search", "profile_id": "demo"},
        headers={"Origin": "http://127.0.0.1:8766"},
    )
    assert response.status_code == 403
    response = catalog_client.post(
        f"{location}/attachments",
        data={
            "csrf_token": catalog_client.app.state.csrf_token,
            "suite_id": "demo-search",
            "profile_id": "demo",
        },
        headers={"Origin": "http://other.test"},
    )
    assert response.status_code == 403
    path = tmp_path / "workspace/fixtures/web/suites/demo-search.yml"
    path.write_text("private-value: [broken")
    response = catalog_post(
        catalog_client, f"{location}/attachments", suite_id="demo-search", profile_id="demo"
    )
    assert response.status_code == 422
    assert "private-value" not in response.text
    assert str(tmp_path) not in response.text


def test_fixed_beta_attachment_view_and_partial_rejection(catalog_client):
    from testforge.web_beta import BASE_URL

    created = catalog_post(catalog_client, "/projects", name="Pilot", url=BASE_URL)
    location = created.headers["location"]
    for suite in ["w7-smoke", "documents-markers", "web-regression"]:
        attached = catalog_post(
            catalog_client, f"{location}/attachments", suite_id=suite, profile_id="ask-toby-beta"
        )
        assert attached.status_code == 303
        detail = attached.headers["location"]
        page = catalog_client.get(detail)
        assert page.status_code == 200
        assert "session" in page.text
        assert 'name="test_id"' not in page.text
        assert "storage_state" not in page.text
        response = catalog_client.get(detail, params={"test_id": "session"})
        assert response.status_code == 422
