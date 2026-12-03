"""Load and validate web suite YAML."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from testforge.web_suites.models import WebSuite


class SuiteLoadError(ValueError):
    """A suite file could not be read or validated."""


def _check_path(value: str, where: str) -> None:
    if not isinstance(value, str) or not value.startswith("/") or value.startswith("//"):
        raise ValueError(f"{where}: must be an exact root-relative path")
    if "\\" in value or "?" in value or "#" in value or "\x00" in value:
        raise ValueError(f"{where}: malformed root-relative path")
    if any(part in {".", ".."} for part in value.split("/")):
        raise ValueError(f"{where}: dot path segments are not allowed")


def _validate_paths(data: Any, file_path: Path) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("tests"), list):
        return
    for test_index, test in enumerate(data["tests"]):
        test_id = test.get("id", test_index) if isinstance(test, dict) else test_index
        steps = test.get("steps") if isinstance(test, dict) else None
        if not isinstance(steps, list):
            continue
        for step_index, step in enumerate(steps):
            if isinstance(step, dict) and step.get("action") in {"goto", "assert_url"}:
                where = f"{file_path}: test {test_id} step {step_index} field path"
                _check_path(step.get("path"), where)


def load_suite(path: Path) -> WebSuite:
    path = Path(path)
    try:
        content = path.read_bytes()
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise SuiteLoadError(f"{path}: cannot load YAML: {exc}") from exc
    return load_suite_bytes(content, path)


def load_suite_bytes(content: bytes, source: Path) -> WebSuite:
    """Validate the exact byte snapshot used by the caller for hashing."""
    source = Path(source)
    try:
        raw = yaml.safe_load(content.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise SuiteLoadError(f"{source}: cannot load YAML: {exc}") from exc
    try:
        _validate_paths(raw, source)
        return WebSuite.model_validate(raw)
    except ValidationError as exc:
        messages = []
        for error in exc.errors():
            loc = error["loc"]
            label = ".".join(str(item) for item in loc)
            if loc[:1] == ("tests",) and len(loc) > 1:
                test_index = loc[1]
                test_id = test_index
                if isinstance(raw, dict) and isinstance(raw.get("tests"), list):
                    tests = raw["tests"]
                    if isinstance(test_index, int) and test_index < len(tests):
                        test = tests[test_index]
                        if isinstance(test, dict):
                            test_id = test.get("id", test_index)
                label = f"test {test_id} field " + ".".join(str(item) for item in loc[2:])
            messages.append(f"{source}: {label}: {error['msg']}")
        raise SuiteLoadError("\n".join(messages)) from exc
    except (TypeError, ValueError) as exc:
        raise SuiteLoadError(f"{source}: {exc}") from exc
