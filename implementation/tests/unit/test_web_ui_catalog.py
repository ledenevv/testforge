"""Offline contracts for the trusted catalog and fresh execution selection."""

from pathlib import Path

import pytest

from testforge import web_ui_catalog


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    suites = root / "fixtures/web/suites"
    profiles = root / "config/web/profiles"
    suites.mkdir(parents=True)
    profiles.mkdir(parents=True)
    (suites / "demo-search.yml").write_bytes(
        Path("fixtures/web/suites/demo-search.yml").read_bytes()
    )
    (profiles / "demo.yml").write_bytes(Path("config/web/profiles/demo.yml").read_bytes())
    return root


def test_catalog_resolves_exact_fresh_bytes_and_one_test(workspace):
    catalog = web_ui_catalog.WebCatalog(workspace)
    selection = catalog.resolve("http://127.0.0.1:8765", "demo-search", "demo", "search-is-visible")
    assert selection.kind == "yaml"
    assert selection.suite.id == "demo-search"
    assert selection.profile.id == "demo"
    assert selection.test_id == "search-is-visible"
    assert selection.suite_bytes == (workspace / "fixtures/web/suites/demo-search.yml").read_bytes()
    assert "demo-search" in [item.id for item in catalog.suites()]
    assert "demo" in [item.id for item in catalog.profiles()]
    profile = workspace / "config/web/profiles/demo.yml"
    profile.write_text(profile.read_text().replace("127.0.0.1:8765", "other.test"))
    with pytest.raises(web_ui_catalog.CatalogError, match="origin"):
        catalog.resolve("http://127.0.0.1:8765", "demo-search", "demo")


@pytest.mark.parametrize(
    "suite,profile,test",
    [
        ("missing", "demo", None),
        ("../demo-search", "demo", None),
        ("demo-search", "../demo", None),
        ("demo-search.yml", "demo", None),
        ("demo-search", "demo", "missing"),
    ],
)
def test_catalog_rejects_unknown_or_path_selection(workspace, suite, profile, test):
    with pytest.raises(web_ui_catalog.CatalogError):
        web_ui_catalog.WebCatalog(workspace).resolve("http://127.0.0.1:8765", suite, profile, test)


def test_catalog_canonical_origin_and_safe_load_failures(workspace):
    catalog = web_ui_catalog.WebCatalog(workspace)
    assert catalog.resolve("HTTP://127.0.0.1:8765/", "demo-search", "demo").suite is not None
    path = workspace / "fixtures/web/suites/demo-search.yml"
    path.write_text("secret-value: [malformed")
    with pytest.raises(web_ui_catalog.CatalogError) as error:
        catalog.resolve("http://127.0.0.1:8765", "demo-search", "demo")
    assert "secret-value" not in str(error.value)
    assert str(workspace) not in str(error.value)
    assert "demo-search" not in [item.id for item in catalog.suites()]


def test_suite_id_mismatch_and_ambiguous_extensions_rejected(workspace):
    path = workspace / "fixtures/web/suites/demo-search.yml"
    original = path.read_text()
    path.write_text(original.replace("id: demo-search", "id: other"))
    catalog = web_ui_catalog.WebCatalog(workspace)
    with pytest.raises(web_ui_catalog.CatalogError):
        catalog.resolve("http://127.0.0.1:8765", "demo-search", "demo")
    path.write_text(original)
    path.with_suffix(".yaml").write_text(original)
    with pytest.raises(web_ui_catalog.CatalogError):
        catalog.resolve("http://127.0.0.1:8765", "demo-search", "demo")


def test_yaml_extension_is_supported(workspace):
    path = workspace / "fixtures/web/suites/demo-search.yml"
    path.rename(path.with_suffix(".yaml"))
    assert (
        web_ui_catalog.WebCatalog(workspace)
        .resolve("http://127.0.0.1:8765", "demo-search", "demo")
        .suite.id
        == "demo-search"
    )


def test_catalog_refuses_file_or_root_links_outside_workspace(workspace, tmp_path):
    source = workspace / "fixtures/web/suites/demo-search.yml"
    external = tmp_path / "external.yml"
    external.write_bytes(source.read_bytes())
    linked = source.parent / "linked.yml"
    try:
        linked.symlink_to(external)
    except OSError:
        pytest.skip("Host does not allow symlinks")
    with pytest.raises(web_ui_catalog.CatalogError):
        web_ui_catalog.WebCatalog(workspace).resolve("http://127.0.0.1:8765", "linked", "demo")


@pytest.mark.parametrize(
    "suite,beta_suite",
    [
        ("w7-smoke", None),
        ("documents-markers", "documents-markers"),
        ("web-regression", "web-regression"),
    ],
)
def test_fixed_beta_metadata_and_whole_suite_only(workspace, suite, beta_suite):
    from testforge.web_beta import BASE_URL

    catalog = web_ui_catalog.WebCatalog(workspace)
    selection = catalog.resolve(BASE_URL, suite, "ask-toby-beta")
    assert selection.kind == "beta"
    assert selection.beta_suite == beta_suite
    assert selection.suite is None and selection.profile is None and selection.suite_bytes is None
    with pytest.raises(web_ui_catalog.CatalogError):
        catalog.resolve(BASE_URL, suite, "ask-toby-beta", "session")
    with pytest.raises(web_ui_catalog.CatalogError):
        catalog.resolve(BASE_URL, suite, "demo")
    with pytest.raises(web_ui_catalog.CatalogError):
        catalog.resolve("https://other.test", suite, "ask-toby-beta")


def test_reserved_beta_profile_cannot_run_yaml_suite(workspace):
    profile = workspace / "config/web/profiles/demo.yml"
    (profile.parent / "ask-toby-beta.yml").write_text(
        profile.read_text().replace("id: demo", "id: ask-toby-beta")
    )
    with pytest.raises(web_ui_catalog.CatalogError):
        web_ui_catalog.WebCatalog(workspace).resolve(
            "http://127.0.0.1:8765", "demo-search", "ask-toby-beta"
        )


@pytest.mark.parametrize("content", ["id: [private-broken", "id: other"])
def test_bad_profile_is_hidden_with_safe_error(workspace, content):
    (workspace / "config/web/profiles/demo.yml").write_text(content)
    catalog = web_ui_catalog.WebCatalog(workspace)
    with pytest.raises(web_ui_catalog.CatalogError) as error:
        catalog.resolve("http://127.0.0.1:8765", "demo-search", "demo")
    assert "private-broken" not in str(error.value)
    assert str(workspace) not in str(error.value)
    assert "demo" not in [item.id for item in catalog.profiles()]


def test_fresh_suite_snapshot_and_valid_profile_id_must_match_file(workspace):
    catalog = web_ui_catalog.WebCatalog(workspace)
    suite_path = workspace / "fixtures/web/suites/demo-search.yml"
    first = catalog.resolve("http://127.0.0.1:8765", "demo-search", "demo")
    suite_path.write_text(suite_path.read_text().replace("Search page smoke", "Updated smoke"))
    second = catalog.resolve("http://127.0.0.1:8765", "demo-search", "demo")
    assert second.title == "Updated smoke"
    assert first.suite_bytes != second.suite_bytes
    profile_path = workspace / "config/web/profiles/demo.yml"
    profile_path.write_text(profile_path.read_text().replace("id: demo", "id: other"))
    with pytest.raises(web_ui_catalog.CatalogError):
        catalog.resolve("http://127.0.0.1:8765", "demo-search", "demo")


def test_suite_root_link_outside_workspace_is_rejected(workspace, tmp_path):
    external = tmp_path / "external-suites"
    external.mkdir()
    (external / "outside.yml").write_bytes(
        (workspace / "fixtures/web/suites/demo-search.yml").read_bytes()
    )
    linked_workspace = tmp_path / "linked-workspace"
    (linked_workspace / "fixtures/web").mkdir(parents=True)
    try:
        (linked_workspace / "fixtures/web/suites").symlink_to(external, target_is_directory=True)
    except OSError:
        pytest.skip("Host does not allow symlinks")
    catalog = web_ui_catalog.WebCatalog(linked_workspace)
    assert "outside" not in [item.id for item in catalog.suites()]
    with pytest.raises(web_ui_catalog.CatalogError):
        catalog._suite("outside")
