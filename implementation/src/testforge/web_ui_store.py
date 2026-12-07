"""Local project registry; URL validation never contacts the target."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl


@dataclass(frozen=True)
class Project:
    id: int
    name: str
    origin: str
    start_path: str


@dataclass(frozen=True)
class Attachment:
    suite_id: str
    profile_id: str


@dataclass(frozen=True)
class RunSnapshot:
    project: Project
    suite_id: str
    suite_title: str
    profile_id: str
    test_id: str | None
    mode: str
    suite_sha256: str | None


@dataclass(frozen=True)
class RunRecord:
    artifact_id: str
    snapshot: RunSnapshot
    status: str
    reason: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None


def _run_record(row: sqlite3.Row) -> RunRecord:
    return RunRecord(
        row["artifact_id"],
        RunSnapshot(
            Project(
                row["project_id"], row["project_name"],
                row["project_origin"], row["project_start_path"],
            ),
            row["suite_id"], row["suite_title"], row["profile_id"], row["test_id"],
            row["mode"], row["suite_sha256"],
        ),
        row["status"], row["reason"], row["created_at"], row["started_at"], row["finished_at"],
    )


def _validate_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("Project name is required.")
    return name


def parse_project_url(url: str) -> tuple[str, str]:
    """Return canonical origin and original path, or a safe validation error."""
    error = "Enter an HTTP(S) URL without credentials, query, or fragment."
    if any(
        character.isspace() or ord(character) < 32 or ord(character) == 127 for character in url
    ):
        raise ValueError(error)
    if any(character in url for character in ("\\", "?", "#")):
        raise ValueError(error)
    try:
        parts = urlsplit(url)
        if (
            parts.scheme.lower() not in {"http", "https"}
            or not parts.netloc
            or "@" in parts.netloc
            or parts.netloc.endswith(":")
        ):
            raise ValueError(error)
        normalized = AnyHttpUrl(url)
    except ValueError:
        raise ValueError(error) from None
    if normalized.host is None:
        raise ValueError(error)
    origin = f"{normalized.scheme}://{normalized.host}"
    if normalized.port not in {None, {"http": 80, "https": 443}[normalized.scheme]}:
        origin += f":{normalized.port}"
    return origin, parts.path or "/"


def _project(row: sqlite3.Row) -> Project:
    return Project(int(row["id"]), str(row["name"]), str(row["origin"]), str(row["start_path"]))


class ProjectStore:
    """Open a connection per operation; reads never bootstrap or mutate storage."""

    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "testforge.sqlite3"

    def _connect(self, *, read_only: bool) -> sqlite3.Connection:
        if read_only:
            connection = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        else:
            connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _has_table(connection: sqlite3.Connection, name: str) -> bool:
        return (
            connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
            ).fetchone()
            is not None
        )

    def list(self) -> list[Project]:
        if not self.path.exists():
            return []
        with closing(self._connect(read_only=True)) as connection:
            if not self._has_table(connection, "products"):
                return []
            return [
                _project(row) for row in connection.execute("SELECT * FROM products ORDER BY id")
            ]

    def get(self, project_id: int) -> Project | None:
        if not 0 < project_id <= 2**63 - 1 or not self.path.exists():
            return None
        with closing(self._connect(read_only=True)) as connection:
            if not self._has_table(connection, "products"):
                return None
            row = connection.execute(
                "SELECT * FROM products WHERE id = ?", (project_id,)
            ).fetchone()
            return _project(row) if row is not None else None

    def create(self, name: str, url: str) -> Project:
        name = _validate_name(name)
        origin, start_path = parse_project_url(url)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect(read_only=False)) as connection, connection:
            connection.execute("BEGIN")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS products ("
                "id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                "origin TEXT NOT NULL, start_path TEXT NOT NULL)"
            )
            cursor = connection.execute(
                "INSERT INTO products (name, origin, start_path) VALUES (?, ?, ?)",
                (name, origin, start_path),
            )
            assert cursor.lastrowid is not None
            return Project(cursor.lastrowid, name, origin, start_path)

    def rename(self, project_id: int, name: str) -> Project | None:
        name = _validate_name(name)
        if not 0 < project_id <= 2**63 - 1 or not self.path.exists():
            return None
        with closing(self._connect(read_only=False)) as connection, connection:
            if not self._has_table(connection, "products"):
                return None
            connection.execute("UPDATE products SET name = ? WHERE id = ?", (name, project_id))
            row = connection.execute(
                "SELECT * FROM products WHERE id = ?", (project_id,)
            ).fetchone()
            return _project(row) if row is not None else None

    def attachments(self, project_id: int) -> list[Attachment]:
        if self.get(project_id) is None:
            return []
        with closing(self._connect(read_only=True)) as connection:
            if (
                connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'attachments'"
                ).fetchone()
                is None
            ):
                return []
            return [
                Attachment(str(row["suite_id"]), str(row["profile_id"]))
                for row in connection.execute(
                    "SELECT suite_id, profile_id FROM attachments WHERE product_id = ? "
                    "ORDER BY suite_id, profile_id",
                    (project_id,),
                )
            ]

    def attach(self, project_id: int, suite_id: str, profile_id: str) -> None:
        """Persist a caller-validated stable pair; repeated attachment is idempotent."""
        if self.get(project_id) is None:
            raise ValueError("Project not found.")
        with closing(self._connect(read_only=False)) as connection, connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS attachments ("
                "product_id INTEGER NOT NULL REFERENCES products(id), "
                "suite_id TEXT NOT NULL, profile_id TEXT NOT NULL, "
                "PRIMARY KEY (product_id, suite_id, profile_id))"
            )
            connection.execute(
                "INSERT OR IGNORE INTO attachments (product_id, suite_id, profile_id) "
                "VALUES (?, ?, ?)",
                (project_id, suite_id, profile_id),
            )

    def claim_run(self, snapshot: RunSnapshot, create_artifact: Callable[[], Path]) -> Path | None:
        """Reserve the single slot and commit its snapshot before starting work."""
        with closing(self._connect(read_only=False)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS runs (
                    artifact_id TEXT PRIMARY KEY NOT NULL,
                    project_id INTEGER NOT NULL,
                    project_name TEXT NOT NULL,
                    project_origin TEXT NOT NULL,
                    project_start_path TEXT NOT NULL,
                    suite_id TEXT NOT NULL,
                    suite_title TEXT NOT NULL,
                    profile_id TEXT NOT NULL,
                    test_id TEXT,
                    mode TEXT NOT NULL,
                    suite_sha256 TEXT,
                    status TEXT NOT NULL CHECK (status IN (
                        'queued', 'running', 'passed', 'failed', 'blocked', 'interrupted'
                    )),
                    reason TEXT,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                    started_at TEXT,
                    finished_at TEXT
                )
            """)
            connection.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS runs_active_slot ON runs ((1))
                WHERE status IN ('queued', 'running')
            """)
            active = connection.execute(
                "SELECT 1 FROM runs WHERE status IN ('queued', 'running')"
            ).fetchone()
            if active is not None:
                return None

            run_dir = create_artifact()
            project = snapshot.project
            connection.execute(
                """
                INSERT INTO runs (
                    artifact_id, project_id, project_name, project_origin, project_start_path,
                    suite_id, suite_title, profile_id, test_id, mode, suite_sha256, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued')
                """,
                (
                    run_dir.name, project.id, project.name, project.origin, project.start_path,
                    snapshot.suite_id, snapshot.suite_title, snapshot.profile_id, snapshot.test_id,
                    snapshot.mode, snapshot.suite_sha256,
                ),
            )
            return run_dir

    def get_run(self, artifact_id: str) -> RunRecord | None:
        if not self.path.exists():
            return None
        with closing(self._connect(read_only=True)) as connection:
            if not self._has_table(connection, "runs"):
                return None
            row = connection.execute(
                "SELECT * FROM runs WHERE artifact_id = ?", (artifact_id,)
            ).fetchone()
        if row is None:
            return None
        return _run_record(row)

    def list_runs(self, project_id: int) -> list[RunRecord]:
        if not self.path.exists() or not 0 < project_id <= 2**63 - 1:
            return []
        with closing(self._connect(read_only=True)) as connection:
            if not self._has_table(connection, "runs"):
                return []
            rows = connection.execute(
                "SELECT * FROM runs WHERE project_id = ? ORDER BY created_at DESC, rowid DESC",
                (project_id,),
            ).fetchall()
        return [_run_record(row) for row in rows]

    def start_run(self, artifact_id: str) -> bool:
        with closing(self._connect(read_only=False)) as connection, connection:
            cursor = connection.execute(
                "UPDATE runs SET status = 'running', "
                "started_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
                "WHERE artifact_id = ? AND status = 'queued'",
                (artifact_id,),
            )
            return cursor.rowcount == 1

    def latest_profile_run(self) -> RunRecord | None:
        """The one shared beta profile has one latest explicit readiness operation."""
        if not self.path.exists():
            return None
        with closing(self._connect(read_only=True)) as connection:
            if not self._has_table(connection, "runs"):
                return None
            row = connection.execute(
                "SELECT * FROM runs WHERE mode IN ('profile-login', 'profile-preflight') "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1"
            ).fetchone()
        return _run_record(row) if row is not None else None

    def finish_run(self, artifact_id: str, status: str, reason: str | None = None) -> None:
        with closing(self._connect(read_only=False)) as connection, connection:
            connection.execute(
                "UPDATE runs SET status = ?, reason = ?, "
                "finished_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
                "WHERE artifact_id = ? AND status = 'running'",
                (status, reason, artifact_id),
            )

    def recover_runs(self) -> None:
        if not self.path.exists():
            return
        with closing(self._connect(read_only=False)) as connection, connection:
            if self._has_table(connection, "runs"):
                connection.execute(
                    "UPDATE runs SET status = 'interrupted', reason = 'process_interrupted', "
                    "finished_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
                    "WHERE status IN ('queued', 'running')"
                )
