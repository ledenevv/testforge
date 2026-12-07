import asyncio
import json

import pytest
import yaml
from typer.testing import CliRunner

from testforge.cli import app
from testforge.providers.base import LLMResponse
from testforge.web_suites import manual_case as module
from testforge.web_suites.manual_case import (
    ManualCaseError,
    generate_manual_case,
    save_manual_case,
)

runner = CliRunner()


class FakeProvider:
    def __init__(self, text=None, error=None):
        self.text = text
        self.error = error
        self.calls = 0
        self.prompt = None

    async def complete(self, prompt, *, max_tokens=None, temperature=None, timeout_sec=None):
        self.calls += 1
        self.prompt = prompt
        assert max_tokens == 2048
        assert timeout_sec == 90
        if self.error:
            raise self.error
        return LLMResponse(text=self.text, tokens_in=1, tokens_out=1, cost_usd=0,
                           duration_sec=0, model="fake", provider="mock")


def response(**overrides):
    data = {
        "schema_version": 1,
        "id": "login-flow",
        "title": "Sign in",
        "preconditions": ["User is logged out"],
        "steps": [
            {"id": "open-login", "action": "Open the login page", "expected": None},
            {"id": "enter-credentials", "action": "Enter the email and password", "expected": "Dashboard appears"},
        ],
        "needs_review": [],
    }
    data.update(overrides)
    return json.dumps(data)


def test_case_generate_command_is_registered():
    result = runner.invoke(app, ["web", "case", "generate", "--help"])
    assert result.exit_code == 0
    assert "--prompt" in result.output and "--out" in result.output


def test_valid_draft_preserves_grounded_expectations_and_marks_unsupported(tmp_path):
    prompt = "User is logged out. Enter the email and password. Dashboard appears."
    provider = FakeProvider(response())
    case = asyncio.run(generate_manual_case(prompt, provider))
    path = tmp_path / "subdir" / "manual.yml"
    save_manual_case(case, path)
    raw = path.read_text(encoding="utf-8")
    saved = yaml.safe_load(raw)
    assert saved["schema_version"] == 1
    assert [step["id"] for step in saved["steps"]] == ["open-login", "enter-credentials"]
    assert saved["steps"][0]["expected"] is None
    assert saved["steps"][1]["expected"] == "Dashboard appears"
    assert saved["preconditions"] == ["User is logged out"]
    assert any("open-login" in item for item in saved["needs_review"])
    assert "Dashboard appears" in raw
    assert provider.calls == 1


def test_generation_prompt_includes_concrete_manual_case_json_example():
    provider = FakeProvider(response())
    asyncio.run(generate_manual_case("Открой главную. Форма поиска должна быть видна.", provider))
    example = provider.prompt.split(
        "JSON shape; adapt all content to the user's prompt and return no markdown fences:\n", 1
    )[1].split("\nUser prompt follows:", 1)[0]
    sample = json.loads(example)
    assert sample["schema_version"] == 1
    assert sample["steps"][0]["expected"] is None
    assert sample["needs_review"]
    assert "Use this example only for the JSON shape" in provider.prompt


@pytest.mark.parametrize(("payload", "message"), [
    ("   ", "empty JSON"),
    ('{"schema_version": 1', "incomplete JSON"),
    ('{"schema_version": ,}', "malformed JSON"),
    (response(steps=[]), "schema validation errors"),
])
def test_provider_output_failure_is_classified_without_echoing_payload(payload, message):
    with pytest.raises(ManualCaseError, match=message) as exc:
        asyncio.run(generate_manual_case("Open home page", FakeProvider(payload)))
    if payload.strip():
        assert payload.strip() not in str(exc.value)


def test_schema_error_never_echoes_arbitrary_provider_field_name():
    payload = response(**{"private-api-key-value": "must-not-be-shown"})
    with pytest.raises(ManualCaseError, match="schema validation errors") as exc:
        asyncio.run(generate_manual_case("Open home page", FakeProvider(payload)))
    assert "private-api-key-value" not in str(exc.value)
    assert "must-not-be-shown" not in str(exc.value)


def test_model_invented_precondition_and_expectation_are_removed():
    prompt = "Click submit."
    case = asyncio.run(generate_manual_case(prompt, FakeProvider(response())))
    assert case.preconditions == []
    assert all(step.expected is None for step in case.steps)
    assert any("precondition" in note for note in case.needs_review)
    assert any("not specified" in note for note in case.needs_review)


@pytest.mark.parametrize("bad", [
    "not json",
    response(steps=[]),
    response(schema_version=2),
    response(steps=[{"id": "same", "action": "a", "expected": None},
                    {"id": "same", "action": "b", "expected": None}]),
    response(extra="forbidden"),
])
def test_invalid_model_output_is_rejected_without_output(tmp_path, bad):
    with pytest.raises(ManualCaseError):
        asyncio.run(generate_manual_case("Click submit", FakeProvider(bad)))
    assert list(tmp_path.iterdir()) == []


def test_provider_failure_does_not_echo_secret_prompt():
    secret = "private details must stay private"
    with pytest.raises(ManualCaseError, match="Provider failed") as exc:
        asyncio.run(generate_manual_case(secret, FakeProvider(error=RuntimeError(secret))))
    assert secret not in str(exc.value)


def test_provider_timeout_is_bounded(monkeypatch):
    class HangingProvider(FakeProvider):
        async def complete(self, *args, **kwargs):
            self.calls += 1
            await asyncio.sleep(1)

    monkeypatch.setattr(module, "DEADLINE_SECONDS", 0.01)
    with pytest.raises(ManualCaseError, match="timed out"):
        asyncio.run(generate_manual_case("Click submit", HangingProvider()))


def test_prompt_limit_is_utf8_bytes():
    with pytest.raises(ManualCaseError, match="32 KiB"):
        asyncio.run(generate_manual_case("я" * (32 * 1024), FakeProvider(response())))


def test_existing_output_fails_before_constructing_provider(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    output = tmp_path / "already.yml"
    output.write_text("keep", encoding="utf-8")
    import testforge.providers.anthropic as anthropic

    monkeypatch.setattr(anthropic, "AnthropicProvider", lambda *a, **k: pytest.fail("provider called"))
    result = runner.invoke(app, ["web", "case", "generate", "--prompt", "x", "--out", str(output)])
    assert result.exit_code == 2
    assert output.read_text(encoding="utf-8") == "keep"


def test_cli_saves_draft_and_prints_review_notes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TESTFORGE_DEEPSEEK_API_KEY", "sk-deepseek-test-key")
    import testforge.providers.deepseek as deepseek

    class StubAdapter(FakeProvider):
        def __init__(self, config):
            assert config.provider == "deepseek"
            assert config.api_key == "sk-deepseek-test-key"
            assert config.model == "deepseek-flash"
            assert config.retries == 0
            assert config.timeout_sec == 90
            super().__init__(response())

    monkeypatch.setattr(deepseek, "DeepSeekProvider", StubAdapter)
    out = tmp_path / "draft.yml"
    result = runner.invoke(app, ["web", "case", "generate", "--prompt",
                                 "Dashboard appears", "--out", str(out)])
    assert result.exit_code == 0
    assert "Needs review:" in result.output
    assert yaml.safe_load(out.read_text(encoding="utf-8"))["needs_review"]


def test_llm_only_config_uses_existing_env_substitution(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTFORGE_DEEPSEEK_API_KEY", "sk-deepseek-config-key")
    config = tmp_path / "config.yml"
    config.write_text("llm:\n  provider: deepseek\n  api_key: ${TESTFORGE_DEEPSEEK_API_KEY}\n", encoding="utf-8")
    loaded = module.load_llm_config(config)
    assert loaded.api_key == "sk-deepseek-config-key"
    assert loaded.model == "deepseek-flash"
    assert loaded.retries == 0
    assert loaded.timeout_sec == 30


def test_w4a_does_not_fall_back_to_anthropic_key(tmp_path, monkeypatch):
    monkeypatch.delenv("TESTFORGE_DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("TESTFORGE_LLM_API_KEY", "sk-ant-do-not-use")
    with pytest.raises(ManualCaseError, match="invalid or unavailable"):
        module.load_llm_config(None)


@pytest.mark.parametrize("llm_yaml", [
    "provider: anthropic\napi_key: ${TESTFORGE_DEEPSEEK_API_KEY}",
    "provider: deepseek\napi_key: ${TESTFORGE_DEEPSEEK_API_KEY}\nbase_url: https://attacker.invalid",
])
def test_w4a_rejects_other_provider_or_endpoint(tmp_path, monkeypatch, llm_yaml):
    monkeypatch.setenv("TESTFORGE_DEEPSEEK_API_KEY", "sk-deepseek-config-key")
    config = tmp_path / "config.yml"
    config.write_text(f"llm:\n  {llm_yaml.replace(chr(10), chr(10) + '  ')}\n", encoding="utf-8")
    with pytest.raises(ManualCaseError, match="invalid or unavailable"):
        module.load_llm_config(config)


def test_llm_config_timeout_is_preserved_or_capped_at_w4a_deadline(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTFORGE_DEEPSEEK_API_KEY", "sk-deepseek-config-key")
    config = tmp_path / "config.yml"
    config.write_text(
        "llm:\n  provider: deepseek\n  api_key: ${TESTFORGE_DEEPSEEK_API_KEY}\n"
        "  timeout_sec: 7\n  max_tokens: 7000\n", encoding="utf-8"
    )
    loaded = module.load_llm_config(config)
    assert loaded.timeout_sec == 7
    assert loaded.max_tokens == 7000


def test_provider_arguments_respect_lower_config_but_never_exceed_w4a_caps():
    class Capture(FakeProvider):
        async def complete(self, prompt, *, max_tokens=None, temperature=None, timeout_sec=None):
            self.calls += 1
            assert (max_tokens, timeout_sec) == (300, 7)
            return LLMResponse(text=response(), tokens_in=1, tokens_out=1, cost_usd=0,
                               duration_sec=0, model="fake", provider="mock")

    asyncio.run(generate_manual_case("Dashboard appears", Capture(),
                                     request_timeout_sec=7, max_tokens=300))


def test_anthropic_adapter_retry_override_is_scoped(monkeypatch):
    import testforge.providers.anthropic as anthropic
    calls = []

    def fake_client(**kwargs):
        calls.append(kwargs)
        return object()

    monkeypatch.setattr(anthropic, "AsyncAnthropic", fake_client)
    from testforge.config import LLMConfig
    config = LLMConfig(provider="anthropic", api_key="sk-ant-test-key")
    anthropic.AnthropicProvider(config)
    anthropic.AnthropicProvider(config, sdk_max_retries=0)
    assert calls == [{"api_key": "sk-ant-test-key"}, {"api_key": "sk-ant-test-key", "max_retries": 0}]


def test_publish_does_not_clobber_concurrent_creator(tmp_path, monkeypatch):
    output = tmp_path / "result.yml"
    original_link = module.os.link

    def competing_link(source, destination):
        output.write_text("competitor", encoding="utf-8")
        return original_link(source, destination)

    monkeypatch.setattr(module.os, "link", competing_link)
    case = module._parse_case(response(), "Dashboard appears")
    with pytest.raises(ManualCaseError, match="already exists"):
        save_manual_case(case, output)
    assert output.read_text(encoding="utf-8") == "competitor"
    assert list(tmp_path.iterdir()) == [output]
