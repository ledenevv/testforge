from __future__ import annotations

import os
import queue
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from testforge import account_lock
from testforge.account_lock import AccountRunBlocked, hold_test_account


@pytest.fixture
def lock_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "private-root"
    monkeypatch.setattr(account_lock, "_lock_root", lambda: root)
    return root


def test_lock_rejects_empty_or_whitespace_account_id(lock_root: Path) -> None:
    for value in ("", "  "):
        with pytest.raises(AccountRunBlocked) as exc:
            with hold_test_account(value):
                pytest.fail("invalid IDs must not enter the protected block")
        assert exc.value.code == "TEST_ACCOUNT_ID_REQUIRED"
        assert "  " not in str(exc.value)


@pytest.mark.parametrize("value", ["id/other", "id\\other", "id!", "x" * 129])
def test_lock_rejects_invalid_account_id(value: str, lock_root: Path) -> None:
    with pytest.raises(AccountRunBlocked) as exc:
        with hold_test_account(value):
            pytest.fail("invalid IDs must not enter the protected block")
    assert exc.value.code == "TEST_ACCOUNT_ID_INVALID"


def test_lock_holds_only_for_context_and_keeps_hashed_placeholder(lock_root: Path) -> None:
    account_id = "AskToby_internal-A_1"
    with hold_test_account(account_id):
        files = list(lock_root.glob("*.lock"))
        assert len(files) == 1
        assert account_id not in files[0].name
        assert files[0].stat().st_size == 0
        with pytest.raises(AccountRunBlocked) as exc:
            with hold_test_account(account_id):
                pytest.fail("concurrent holder should block")
        assert exc.value.code == "ACCOUNT_IN_USE"
        assert account_id not in str(exc.value)
        with pytest.raises(AccountRunBlocked) as repeated:
            with hold_test_account(account_id):
                pytest.fail("repeated contention must remain blocked")
        assert repeated.value.code == "ACCOUNT_IN_USE"
    assert files[0].exists()
    with hold_test_account(account_id):
        pass


def test_lock_is_released_when_protected_code_raises(lock_root: Path) -> None:
    with pytest.raises(ValueError, match="expected"):
        with hold_test_account("slot-1"):
            raise ValueError("expected")
    with hold_test_account("slot-1"):
        pass


def test_different_accounts_can_be_held_at_once(lock_root: Path) -> None:
    with hold_test_account("slot-a"), hold_test_account("slot-b"):
        assert len(list(lock_root.glob("*.lock"))) == 2


def test_unavailable_root_raises_safe_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unavailable_root = tmp_path / "not-a-directory"
    unavailable_root.write_text("block", encoding="utf-8")
    monkeypatch.setattr(account_lock, "_lock_root", lambda: unavailable_root)
    with pytest.raises(AccountRunBlocked) as exc:
        with hold_test_account("slot-1"):
            pytest.fail("unavailable lock must fail closed")
    assert exc.value.code == "ACCOUNT_LOCK_UNAVAILABLE"
    assert str(tmp_path) not in str(exc.value)


def test_other_thread_cannot_acquire_held_account(lock_root: Path) -> None:
    entered = threading.Event()
    finished = threading.Event()
    result: list[str] = []

    def contender() -> None:
        entered.set()
        try:
            with hold_test_account("slot-1"):
                result.append("acquired")
        except AccountRunBlocked as exc:
            result.append(exc.code)
        finally:
            finished.set()

    with hold_test_account("slot-1"):
        thread = threading.Thread(target=contender)
        thread.start()
        assert entered.wait(2)
        assert finished.wait(2)
    thread.join(timeout=2)
    assert result == ["ACCOUNT_IN_USE"]


def test_child_process_blocks_until_parent_releases(lock_root: Path) -> None:
    child_code = textwrap.dedent(
        """
        import os
        import sys
        from pathlib import Path
        from testforge import account_lock
        from testforge.account_lock import AccountRunBlocked, hold_test_account
        account_lock._lock_root = lambda: Path(os.environ["TF_LOCK_ROOT"])
        print("ready", flush=True)
        try:
            with hold_test_account("shared-slot"):
                print("acquired", flush=True)
        except AccountRunBlocked as exc:
            print(exc.code, flush=True)
        """
    )
    env = os.environ.copy()
    env["TF_LOCK_ROOT"] = str(lock_root)
    env["PYTHONPATH"] = str(Path(__file__).parents[2] / "src")
    with hold_test_account("shared-slot"):
        child = subprocess.Popen(
            [sys.executable, "-c", child_code],
            cwd=Path(__file__).parents[2],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            output, _ = child.communicate(timeout=5)
            assert output.splitlines() == ["ready", "ACCOUNT_IN_USE"]
            assert child.returncode == 0
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def test_child_process_crash_releases_lock(lock_root: Path) -> None:
    child_code = textwrap.dedent(
        """
        import os
        import sys
        import time
        from pathlib import Path
        from testforge import account_lock
        from testforge.account_lock import hold_test_account
        account_lock._lock_root = lambda: Path(os.environ["TF_LOCK_ROOT"])
        with hold_test_account("crash-slot"):
            print("acquired", flush=True)
            time.sleep(60)
        """
    )
    env = os.environ.copy()
    env["TF_LOCK_ROOT"] = str(lock_root)
    env["PYTHONPATH"] = str(Path(__file__).parents[2] / "src")
    child = subprocess.Popen(
        [sys.executable, "-c", child_code],
        cwd=Path(__file__).parents[2],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        ready: queue.Queue[str] = queue.Queue()
        reader = threading.Thread(target=lambda: ready.put(child.stdout.readline()), daemon=True)
        reader.start()
        assert ready.get(timeout=5).strip() == "acquired"
        child.kill()
        assert child.wait(timeout=5) is not None
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
    with hold_test_account("crash-slot"):
        pass


def test_protected_os_error_propagates_unchanged(lock_root: Path) -> None:
    expected = OSError("protected operation failed")
    with pytest.raises(OSError) as exc:
        with hold_test_account("slot-1"):
            raise expected
    assert exc.value is expected
    with hold_test_account("slot-1"):
        pass
