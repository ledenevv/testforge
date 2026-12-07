"""Safe local projection of explicit profile operations; never authorizes a run."""

import hmac
import json
import os
from dataclasses import dataclass
from pathlib import Path

from testforge import web_beta
from testforge.web_execution import _KNOWN_CODES

PROFILE_MODES = frozenset({"profile-login", "profile-preflight"})


def profile_fingerprint(key: bytes) -> str:
    local = os.getenv("LOCALAPPDATA")
    profile = str((Path(local) / web_beta.PROFILE_NAME).resolve()) if local else None
    configuration = ["testforge-ui-profile-v1", web_beta.BASE_URL, profile,
                     os.getenv("E2E_EXPECTED_ACCOUNT_ID")]
    return hmac.digest(key, json.dumps(configuration).encode("utf-8"), "sha256").hex()


def profile_reason(reason: object) -> str | None:
    return reason if isinstance(reason, str) and reason in _KNOWN_CODES else None


@dataclass(frozen=True)
class ProfileReadiness:
    status: str = "unknown"
    reason: str | None = None
    checked_at: str | None = None
    active: bool = False


def project_readiness(run, fingerprint: str) -> ProfileReadiness:
    if run is None or run.snapshot.suite_sha256 != fingerprint:
        return ProfileReadiness()
    if run.status in {"queued", "running"}:
        return ProfileReadiness(active=True)
    reason = profile_reason(run.reason)
    if run.status == "passed" and reason is None:
        status = "ready"
    elif reason == "ACCOUNT_MISMATCH":
        status = "wrong-account"
    elif reason in {"SESSION_UNAUTHORIZED", "SESSION_INACTIVE"}:
        status = "expired/inactive"
    else:
        status = "unknown"
    return ProfileReadiness(status, reason, run.finished_at)
