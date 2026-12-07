"""Per-user advisory locks for runs against shared test accounts."""

from __future__ import annotations

import errno
import hashlib
import os
import re
import sys
import threading
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO, Iterator


_MESSAGES = {
    "ACCOUNT_IN_USE": "The test account already has an active run.",
    "ACCOUNT_LOCK_UNAVAILABLE": "Test account locking is unavailable.",
    "TEST_ACCOUNT_ID_REQUIRED": "A test account ID is required.",
    "TEST_ACCOUNT_ID_INVALID": "The test account ID is invalid.",
    "TELEGRAM_ACCOUNT_MISMATCH": "The Telegram account does not match the configured test account.",
    "TELEGRAM_ACCOUNT_UNVERIFIED": "The Telegram account could not be verified.",
}
_ACCOUNT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z", re.ASCII)
_active_lock_guard = threading.Lock()
_active_paths: set[str] = set()


class AccountRunBlocked(RuntimeError):
    """A test account run cannot safely start."""

    def __init__(self, code: str) -> None:
        if code not in _MESSAGES:
            raise ValueError("unsupported account lock error code")
        super().__init__(_MESSAGES[code])
        self.code = code


def _lock_root() -> Path:
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if not local_app_data:
            raise OSError("per-user state directory is unavailable")
        return Path(local_app_data) / "TestForge" / "account-locks"
    state_home = os.environ.get("XDG_STATE_HOME")
    state_dir = Path(state_home) if state_home else Path.home() / ".local" / "state"
    return state_dir / "testforge" / "account-locks"


def _acquire(handle: IO[bytes]) -> None:
    handle.seek(0)
    if sys.platform == "win32":
        import msvcrt

        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN) or getattr(exc, "winerror", None) == 33:
                raise AccountRunBlocked("ACCOUNT_IN_USE") from None
            raise
    else:
        import fcntl
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                raise AccountRunBlocked("ACCOUNT_IN_USE") from None
            raise


@contextmanager
def hold_test_account(account_id: str) -> Iterator[None]:
    """Exclusively reserve an account ID for this process context."""
    if not isinstance(account_id, str) or not account_id.strip():
        raise AccountRunBlocked("TEST_ACCOUNT_ID_REQUIRED")
    if account_id != account_id.strip() or _ACCOUNT_ID.fullmatch(account_id) is None:
        raise AccountRunBlocked("TEST_ACCOUNT_ID_INVALID")

    filename = hashlib.sha256(account_id.encode("utf-8")).hexdigest() + ".lock"
    handle: IO[bytes] | None = None
    claimed_key: str | None = None
    try:
        try:
            path = _lock_root() / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            key = os.fspath(path)
            with _active_lock_guard:
                if key in _active_paths:
                    raise AccountRunBlocked("ACCOUNT_IN_USE")
                _active_paths.add(key)
                claimed_key = key
            handle = path.open("a+b")
            _acquire(handle)
        except OSError:
            raise AccountRunBlocked("ACCOUNT_LOCK_UNAVAILABLE") from None
        yield
    finally:
        if handle is not None:
            with suppress(OSError):
                handle.close()
        if claimed_key is not None:
            with _active_lock_guard:
                _active_paths.discard(claimed_key)
