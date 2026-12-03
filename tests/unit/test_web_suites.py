from pathlib import Path

import pytest
from pydantic import ValidationError

from testforge.web_suites.loader import SuiteLoadError, load_suite
from testforge.web_suites.models import WebSuite
from testforge.web_suites.profiles import ProfileLoadError, load_named_profile, load_profile

VALID_SUITE = """
schema_version: 1
id: demo-search
title: Demo search
tests:
  - id: search-visible
    title: Search is visible
    steps:
      - action: goto
        path: /
      - action: assert_visible
        locator: {kind: role, role: searchbox, name: Search}
"""


def test_load_suite_returns_typed_model(tmp_path):
    path = tmp_path / "demo.yml"
    path.write_text(VALID_SUITE, encoding="utf-8")

    suite = load_suite(path)

    assert isinstance(suite, WebSuite)
    assert suite.id == "demo-search"
    assert suite.tests[0].steps[1].action == "assert_visible"


@pytest.mark.parametrize(
    ("edit", "context"),
    [
        (lambda s: s.replace("action: goto", "action: hover"), "action"),
        (lambda s: s.replace("schema_version: 1", "schema_version: 1\nunknown: true"), "unknown"),
        (
            lambda s: s.replace("id: search-visible", "id: duplicate").replace(
                "title: Search is visible",
                "title: Search is visible\n    steps:\n"
                "      - action: assert_visible\n"
                "        locator: {kind: text, value: Go}\n"
                "  - id: duplicate\n    title: Duplicate\n"
                "    steps:\n      - action: assert_visible\n"
                "        locator: {kind: text, value: Go}",
            ),
            "unique",
        ),
        (
            lambda s: s.replace(
                "      - action: assert_visible\n"
                "        locator: {kind: role, role: searchbox, name: Search}\n",
                "",
            ),
            "assert",
        ),
        (lambda s: s.replace("path: /", "path: https://example.com"), "path"),
        (
            lambda s: s.replace(
                "locator: {kind: role, role: searchbox, name: Search}",
                "locator: {kind: role, role: searchbox, name: Search, surprise: true}",
            ),
            "surprise",
        ),
    ],
)
def test_load_suite_rejects_invalid_data_with_file_context(tmp_path, edit, context):
    path = tmp_path / "broken.yml"
    path.write_text(edit(VALID_SUITE), encoding="utf-8")

    with pytest.raises(SuiteLoadError) as error:
        load_suite(path)

    assert str(path) in str(error.value)
    assert context in str(error.value).lower()


def test_load_suite_reports_yaml_syntax_error(tmp_path):
    path = tmp_path / "broken.yml"
    path.write_text("tests: [", encoding="utf-8")

    with pytest.raises(SuiteLoadError, match="broken.yml"):
        load_suite(path)


def test_load_profile_accepts_local_demo(tmp_path):
    path = tmp_path / "demo.yml"
    path.write_text(
        "id: demo\nbase_url: http://127.0.0.1:8765\n"
        "allowed_origins: [http://127.0.0.1:8765]\nallowed_paths: [/]\n",
        encoding="utf-8",
    )

    profile = load_profile(path)

    assert profile.id == "demo"
    assert profile.allowed_paths == ["/"]


def test_load_profile_preserves_ipv6_brackets_in_origins(tmp_path):
    path = tmp_path / "ipv6.yml"
    path.write_text(
        'id: ipv6\nbase_url: "http://[::1]:8765"\n'
        'allowed_origins: ["http://[::1]:8765"]\nallowed_paths: [/]\n',
        encoding="utf-8",
    )

    profile = load_profile(path)

    assert profile.base_url == "http://[::1]:8765"
    assert profile.allowed_origins == ["http://[::1]:8765"]


@pytest.mark.parametrize(
    "body",
    [
        "id: demo\nbase_url: https://user:pass@example.com\n"
        "allowed_origins: [https://example.com]\nallowed_paths: [/]\n",
        "id: demo\nbase_url: http://127.0.0.1:8765\n"
        "allowed_origins: [http://127.0.0.1:8765]\nallowed_paths: [relative/path]\n",
    ],
)
def test_load_profile_rejects_invalid_origin_or_path(tmp_path, body):
    path = tmp_path / "bad.yml"
    path.write_text(body, encoding="utf-8")

    with pytest.raises(ProfileLoadError):
        load_profile(path)


def test_named_profile_validates_id_before_path_resolution(tmp_path):
    with pytest.raises(ProfileLoadError, match="ID"):
        load_named_profile("../demo", project_root=tmp_path)


def test_named_profile_resolves_expected_project_path_and_checks_embedded_id(tmp_path):
    profile_dir = tmp_path / "config" / "web" / "profiles"
    profile_dir.mkdir(parents=True)
    (profile_dir / "demo.yml").write_text(
        "id: other\nbase_url: http://127.0.0.1:8765\n"
        "allowed_origins: [http://127.0.0.1:8765]\nallowed_paths: [/]\n",
        encoding="utf-8",
    )

    with pytest.raises(ProfileLoadError, match="does not match"):
        load_named_profile("demo", project_root=tmp_path)
