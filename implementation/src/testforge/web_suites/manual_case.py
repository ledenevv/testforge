"""Draft an editable ManualCase v1 from a user prompt."""

import asyncio
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from testforge.config import LLMConfig, substitute_env_vars
from testforge.providers.base import LLMProvider

MAX_PROMPT_BYTES = 32 * 1024
MAX_OUTPUT_TOKENS = 2048
DEADLINE_SECONDS = 90


class ManualCaseError(ValueError):
    """Safe user-facing generation error."""


class ManualCaseStep(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, pattern=r"^[a-z0-9_-]+$")
    action: str = Field(min_length=1)
    expected: str | None = Field(min_length=1)


class ManualCase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    schema_version: Literal[1]
    id: str = Field(min_length=1, pattern=r"^[a-z0-9_-]+$")
    title: str = Field(min_length=1)
    preconditions: list[str]
    steps: list[ManualCaseStep] = Field(min_length=1)
    needs_review: list[str]

    @field_validator("steps")
    @classmethod
    def unique_step_ids(cls, steps: list[ManualCaseStep]) -> list[ManualCaseStep]:
        ids = [step.id for step in steps]
        if len(ids) != len(set(ids)):
            raise ValueError("step IDs must be unique")
        return steps


def load_llm_config(path: Path | None) -> LLMConfig:
    """Load the W4a DeepSeek settings without requiring Telegram config."""
    if path is None:
        key = os.getenv("TESTFORGE_DEEPSEEK_API_KEY", "")
        try:
            return LLMConfig(
                provider="deepseek", api_key=key, model="deepseek-flash",
                retries=0, timeout_sec=90,
            )
        except ValidationError as exc:
            raise ManualCaseError("LLM configuration is invalid or unavailable.") from exc
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        llm = raw.get("llm") if isinstance(raw, dict) else None
        if not isinstance(llm, dict):
            raise ValueError
        if llm.get("provider", "deepseek") != "deepseek":
            raise ValueError
        allowed_settings = {
            "provider", "api_key", "model", "temperature", "max_tokens",
            "timeout_sec", "retries",
        }
        if set(llm) - allowed_settings:
            raise ValueError
        configured_key = llm.get("api_key")
        if isinstance(configured_key, str) and configured_key.startswith("${"):
            if configured_key != "${TESTFORGE_DEEPSEEK_API_KEY}":
                raise ValueError
        resolved = substitute_env_vars(llm)
        resolved["provider"] = "deepseek"
        resolved.setdefault("model", "deepseek-flash")
        if not resolved.get("api_key"):
            resolved["api_key"] = os.getenv("TESTFORGE_DEEPSEEK_API_KEY", "")
        # W4a is a single provider attempt with its own deadline.
        resolved["retries"] = 0
        resolved["timeout_sec"] = min(
            int(resolved.get("timeout_sec", LLMConfig.model_fields["timeout_sec"].default)),
            DEADLINE_SECONDS,
        )
        return LLMConfig.model_validate(resolved)
    except Exception as exc:
        raise ManualCaseError("LLM configuration is invalid or unavailable.") from exc


def _norm(value: str) -> str:
    return " ".join(re.findall(r"\w+", value.casefold()))


def _ground_case(case: ManualCase, prompt: str) -> ManualCase:
    """Drop model-invented requirements and attach a visible review note."""
    source = _norm(prompt)
    review = list(case.needs_review)
    preconditions: list[str] = []
    for precondition in case.preconditions:
        if _norm(precondition) in source:
            preconditions.append(precondition)
        else:
            review.append(f"Review precondition: {precondition} (not specified in the prompt).")
    steps: list[ManualCaseStep] = []
    for step in case.steps:
        expected = step.expected
        if expected is not None and _norm(expected) not in source:
            review.append(f"Review expected result for {step.id}: not specified in the prompt.")
            expected = None
        elif expected is None:
            review.append(f"Specify or confirm expected result for {step.id}.")
        steps.append(step.model_copy(update={"expected": expected}))
    return case.model_copy(update={
        "preconditions": preconditions,
        "steps": steps,
        "needs_review": list(dict.fromkeys(review)),
    })


def _parse_case(text: str, prompt: str) -> ManualCase:
    if not text.strip():
        raise ManualCaseError("Provider returned empty JSON content.")
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        if exc.pos >= len(text.rstrip()) or exc.msg.startswith("Unterminated"):
            message = "Provider returned incomplete JSON content."
        else:
            message = "Provider returned malformed JSON content."
        raise ManualCaseError(message) from exc
    try:
        case = ManualCase.model_validate(raw)
    except ValidationError as exc:
        known_fields = (
            "schema_version", "id", "title", "preconditions", "steps",
            "action", "expected", "needs_review",
        )
        known_kinds = {
            "missing": "missing",
            "extra_forbidden": "unexpected field",
            "string_type": "invalid type",
            "list_type": "invalid type",
            "string_too_short": "invalid value",
            "string_pattern_mismatch": "invalid value",
            "list_too_short": "invalid value",
            "literal_error": "invalid value",
            "value_error": "invalid value",
        }
        fields = {
            part
            for error in exc.errors()
            for part in error.get("loc", ())
            if isinstance(part, str) and part in known_fields
        }
        kinds = {
            known_kinds.get(error.get("type"), "invalid value")
            for error in exc.errors()
        }
        field_summary = ", ".join(field for field in known_fields if field in fields)
        kind_summary = ", ".join(sorted(kinds))
        details = "; ".join(value for value in (field_summary, kind_summary) if value)
        raise ManualCaseError(
            f"Provider returned a ManualCase draft with schema validation errors ({details})."
        ) from exc
    except (TypeError, ValueError) as exc:
        raise ManualCaseError("Provider returned a ManualCase draft with schema validation errors.") from exc
    return _ground_case(case, prompt)


def _publish_no_clobber(path: Path, content: str) -> None:
    """Atomically create output with hard-link semantics (including dangling links)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as stream:
            temporary = stream.name
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    except FileExistsError as exc:
        raise ManualCaseError("Output path already exists; choose a new path.") from exc
    except OSError as exc:
        raise ManualCaseError("Could not safely publish the output file.") from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass


async def generate_manual_case(
    prompt: str,
    provider: LLMProvider,
    *,
    request_timeout_sec: int = DEADLINE_SECONDS,
    max_tokens: int = MAX_OUTPUT_TOKENS,
) -> ManualCase:
    if not prompt.strip() or len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES:
        raise ManualCaseError("Prompt is empty or exceeds the 32 KiB limit.")
    system_prompt = (
        "Return only valid JSON for ManualCase v1 with fields schema_version, id, title, "
        "preconditions (array of strings), steps (ordered array of {id, action, expected}), "
        "and needs_review (array of strings). Use unique stable lowercase step IDs. "
        "Reuse the user's exact wording for expectations and preconditions. Never invent "
        "requirements; use null for unspecified expected results and add a readable review note. "
        "Include at least one useful action step. Use this example only for the JSON shape; "
        "adapt all content to the user's prompt and return no markdown fences:\n"
        '{"schema_version":1,"id":"open-home","title":"Open home page",'
        '"preconditions":[],"steps":[{"id":"open-home","action":"Open the home page",'
        '"expected":null}],"needs_review":["Specify or confirm expected result for open-home."]}'
        "\nUser prompt follows:\n"
    )
    started = time.monotonic()
    try:
        response = await asyncio.wait_for(
            provider.complete(
                system_prompt + prompt,
                max_tokens=min(max_tokens, MAX_OUTPUT_TOKENS),
                timeout_sec=min(request_timeout_sec, DEADLINE_SECONDS),
            ),
            timeout=max(0.001, DEADLINE_SECONDS - (time.monotonic() - started)),
        )
    except Exception as exc:
        raise ManualCaseError("Provider failed or timed out while drafting the case.") from exc
    return _parse_case(response.text, prompt)


def serialize_manual_case(case: ManualCase) -> str:
    return yaml.safe_dump(case.model_dump(mode="json"), allow_unicode=True, sort_keys=False)


def save_manual_case(case: ManualCase, path: Path) -> None:
    _publish_no_clobber(Path(path), serialize_manual_case(case))
