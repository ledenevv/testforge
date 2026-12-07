"""DeepSeek provider for W4a, using its OpenAI-compatible API."""

import asyncio

try:
    from openai import AsyncOpenAI
except ImportError as exc:
    raise ImportError(
        "The 'openai' package is required for DeepSeekProvider. Install it with: pip install openai"
    ) from exc

from testforge.config import LLMConfig
from testforge.providers.base import LLMProvider, LLMResponse

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
MAX_OUTPUT_TOKENS = 2048


class DeepSeekProvider(LLMProvider):
    """Single-attempt DeepSeek chat completion adapter."""

    def __init__(self, config: LLMConfig):
        if config.provider != "deepseek":
            raise ValueError(f"Invalid provider: {config.provider}. Expected 'deepseek'.")
        self.config = config
        self.client = AsyncOpenAI(
            api_key=config.api_key,
            base_url=DEEPSEEK_BASE_URL,
            max_retries=0,
        )

    async def complete(
        self,
        prompt: str,
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        timeout_sec: int | None = None,
    ) -> LLMResponse:
        if not prompt or not prompt.strip():
            raise ValueError("Prompt cannot be empty or whitespace-only")
        limit = min(max_tokens or self.config.max_tokens, MAX_OUTPUT_TOKENS)
        timeout = timeout_sec or self.config.timeout_sec
        try:
            with self._measure_time() as timer:
                response = await asyncio.wait_for(
                    self.client.chat.completions.create(
                        model=self.config.model,
                        max_tokens=limit,
                        temperature=(
                            temperature if temperature is not None else self.config.temperature
                        ),
                        messages=[{"role": "user", "content": prompt}],
                        response_format={"type": "json_object"},
                        extra_body={"thinking": {"type": "disabled"}},
                        timeout=timeout,
                    ),
                    timeout=timeout,
                )
            if not response.choices or not response.choices[0].message.content:
                raise ValueError("DeepSeek returned empty JSON content")
            usage = response.usage
            tokens_in = usage.prompt_tokens if usage else 0
            tokens_out = usage.completion_tokens if usage else 0
            return LLMResponse(
                text=response.choices[0].message.content,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=0.0,
                duration_sec=timer.duration,
                model=self.config.model,
                provider="deepseek",
                metadata={"cost_status": "unknown", "response_id": response.id},
            )
        except Exception as exc:
            raise RuntimeError("DeepSeek API request failed or returned empty content") from exc

    def count_tokens(self, text: str) -> int:
        return len(text) // 4

    def calculate_cost(self, tokens_in: int, tokens_out: int) -> float:
        """Return the schema-required placeholder; DeepSeek cost is not measured here."""
        return 0.0
