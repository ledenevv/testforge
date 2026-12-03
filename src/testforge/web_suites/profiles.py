"""Web profile schemas and safe local profile lookup."""

import re
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

_PROFILE_ID = re.compile(r"^[a-z0-9_-]+$")


class ProfileLoadError(ValueError):
    """A profile file could not be read or validated."""


def _origin(value: str, field: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{field} must be an HTTP(S) origin")
    if parsed.username or parsed.password:
        raise ValueError(f"{field} cannot contain credentials")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError(f"{field} must contain only an origin")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"{field} has an invalid port") from exc
    host = parsed.hostname
    if not host:
        raise ValueError(f"{field} must include a host")
    if ":" in host:
        host = f"[{host}]"
    return f"{parsed.scheme}://{host}" + (f":{port}" if port is not None else "")


def _path(value: str) -> str:
    if not isinstance(value, str) or not value.startswith("/") or value.startswith("//"):
        raise ValueError("allowed_paths entries must be exact root-relative paths")
    if "\\" in value or "?" in value or "#" in value:
        raise ValueError("allowed_paths entries must be exact root-relative paths")
    if any(part in {".", ".."} for part in value.split("/")):
        raise ValueError("allowed_paths entries cannot contain dot path segments")
    return value


class WebProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, pattern=r"^[a-z0-9_-]+$")
    base_url: str
    allowed_origins: list[str] = Field(min_length=1)
    allowed_paths: list[str] = Field(min_length=1)

    @field_validator("base_url")
    @classmethod
    def valid_base_origin(cls, value: str) -> str:
        return _origin(value, "base_url")

    @field_validator("allowed_origins")
    @classmethod
    def valid_origins(cls, values: list[str]) -> list[str]:
        return [_origin(value, "allowed_origins entry") for value in values]

    @field_validator("allowed_paths")
    @classmethod
    def valid_paths(cls, values: list[str]) -> list[str]:
        return [_path(value) for value in values]

    @model_validator(mode="after")
    def base_origin_is_allowed(self) -> "WebProfile":
        base = _origin(self.base_url, "base_url")
        if base not in self.allowed_origins:
            raise ValueError("base_url origin must appear in allowed_origins")
        return self


def load_profile(path: Path) -> WebProfile:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return WebProfile.model_validate(raw)
    except (
        OSError,
        UnicodeDecodeError,
        yaml.YAMLError,
        ValidationError,
        TypeError,
        ValueError,
    ) as exc:
        raise ProfileLoadError(f"{path}: invalid web profile: {exc}") from exc


def load_named_profile(profile_id: str, project_root: Path = Path(".")) -> WebProfile:
    if not isinstance(profile_id, str) or not _PROFILE_ID.fullmatch(profile_id):
        raise ProfileLoadError(f"Invalid profile ID: {profile_id!r}")
    path = Path(project_root) / "config" / "web" / "profiles" / f"{profile_id}.yml"
    profile = load_profile(path)
    if profile.id != profile_id:
        raise ProfileLoadError(f"{path}: profile ID does not match requested ID {profile_id!r}")
    return profile
