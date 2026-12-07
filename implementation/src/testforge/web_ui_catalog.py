"""Trusted, read-only suite catalog and fresh UI execution selections."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from testforge.web_beta import BASE_URL
from testforge.web_execution import BETA_SUITE_METADATA
from testforge.web_suites.loader import load_suite_bytes
from testforge.web_suites.models import WebSuite
from testforge.web_suites.profiles import WebProfile, load_profile
from testforge.web_ui_store import parse_project_url

_ID = re.compile(r"[a-z0-9_-]+\Z")
_BETA_IDS = {
    "w7-smoke": None,
    "documents-markers": "documents-markers",
    "web-regression": "web-regression",
}
_BETA_TITLES = {
    "w7-smoke": "Ask-Toby W7 smoke",
    "documents-markers": "Ask-Toby documents and markers",
    "web-regression": "Ask-Toby web regression",
}


class CatalogError(ValueError):
    """Safe user-facing selection error; never contains loader input or paths."""


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    title: str
    status: str = "configured"


@dataclass(frozen=True)
class TestPreview:
    id: str
    title: str
    steps: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedSelection:
    kind: Literal["yaml", "beta"]
    suite_id: str
    profile_id: str
    test_id: str | None
    title: str
    tests: tuple[TestPreview, ...]
    suite: WebSuite | None = None
    profile: WebProfile | None = None
    suite_bytes: bytes | None = None
    beta_suite: str | None = None

    @property
    def requires_write_confirmation(self) -> bool:
        return self.kind == "beta" and self.beta_suite != "web-regression"


class WebCatalog:
    """Resolve only flat IDs under the two fixed workspace catalog roots."""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = Path(workspace_root).resolve()

    @staticmethod
    def _id(value: str) -> None:
        if not isinstance(value, str) or not _ID.fullmatch(value):
            raise CatalogError("Unknown catalog selection.")

    def _root(self, relative: str) -> Path:
        root = (self.workspace_root / relative).resolve(strict=True)
        if not root.is_relative_to(self.workspace_root):
            raise CatalogError("Catalog item is unavailable.")
        return root

    def _file(self, relative: str, item_id: str, extensions: tuple[str, ...]) -> Path:
        self._id(item_id)
        root = self._root(relative)
        candidates = [root / f"{item_id}{extension}" for extension in extensions]
        existing = [path for path in candidates if path.exists() or path.is_symlink()]
        if len(existing) != 1:
            raise CatalogError("Catalog item is unavailable.")
        resolved = existing[0].resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise CatalogError("Catalog item is unavailable.")
        return resolved

    def _suite(self, suite_id: str) -> tuple[WebSuite, bytes]:
        try:
            path = self._file("fixtures/web/suites", suite_id, (".yml", ".yaml"))
            content = path.read_bytes()
            suite = load_suite_bytes(content, path)
            if suite.id != suite_id or suite_id in _BETA_IDS:
                raise CatalogError("Catalog item is unavailable.")
            return suite, content
        except (OSError, RuntimeError, ValueError):
            raise CatalogError("Suite is unavailable or invalid.") from None

    def _profile(self, profile_id: str) -> WebProfile:
        try:
            if profile_id == "ask-toby-beta":
                raise CatalogError("Reserved profile ID.")
            path = self._file("config/web/profiles", profile_id, (".yml",))
            profile = load_profile(path)
            if profile.id != profile_id:
                raise CatalogError("Profile ID does not match.")
            return profile
        except (OSError, RuntimeError, ValueError):
            raise CatalogError("Profile is unavailable or invalid.") from None

    def _ids(self, relative: str, extensions: tuple[str, ...]) -> list[str]:
        try:
            return sorted(
                {
                    path.stem
                    for path in self._root(relative).iterdir()
                    if path.suffix in extensions and _ID.fullmatch(path.stem)
                }
            )
        except (OSError, RuntimeError, CatalogError):
            return []

    def suites(self) -> list[CatalogEntry]:
        entries = [CatalogEntry(key, _BETA_TITLES[key], "unknown") for key in _BETA_IDS]
        for item_id in self._ids("fixtures/web/suites", (".yml", ".yaml")):
            try:
                suite, _ = self._suite(item_id)
                entries.append(CatalogEntry(item_id, suite.title))
            except CatalogError:
                continue
        return entries

    def profiles(self) -> list[CatalogEntry]:
        entries = [CatalogEntry("ask-toby-beta", "Ask-Toby beta", "unknown")]
        for item_id in self._ids("config/web/profiles", (".yml",)):
            if item_id == "ask-toby-beta":
                continue
            try:
                self._profile(item_id)
                entries.append(CatalogEntry(item_id, item_id))
            except CatalogError:
                continue
        return entries

    def resolve(
        self, project_origin: str, suite_id: str, profile_id: str, test_id: str | None = None
    ) -> ResolvedSelection:
        """Re-read and validate every selection; no network, browser or run storage."""
        self._id(suite_id)
        self._id(profile_id)
        if test_id is not None:
            self._id(test_id)
        profile = None if suite_id in _BETA_IDS else self._profile(profile_id)
        try:
            origin, _ = parse_project_url(project_origin)
            expected, _ = parse_project_url(BASE_URL if profile is None else profile.base_url)
        except CatalogError:
            raise
        except ValueError:
            raise CatalogError("Project or profile origin is invalid.") from None
        if origin != expected:
            raise CatalogError("Project and profile origin must match.")
        if suite_id in _BETA_IDS:
            if profile_id != "ask-toby-beta" or test_id is not None:
                raise CatalogError(
                    "Fixed beta suites require the Ask-Toby profile and the whole suite."
                )
            beta_suite = _BETA_IDS[suite_id]
            phases = BETA_SUITE_METADATA[beta_suite][1]
            return ResolvedSelection(
                "beta",
                suite_id,
                profile_id,
                None,
                _BETA_TITLES[suite_id],
                (TestPreview(suite_id, _BETA_TITLES[suite_id], tuple(phases)),),
                beta_suite=beta_suite,
            )
        suite, content = self._suite(suite_id)
        selected = [test for test in suite.tests if test_id is None or test.id == test_id]
        if not selected:
            raise CatalogError("Unknown test selection.")
        previews = tuple(
            TestPreview(test.id, test.title, tuple(step.action for step in test.steps))
            for test in selected
        )
        return ResolvedSelection(
            "yaml", suite_id, profile_id, test_id, suite.title, previews, suite, profile, content
        )
