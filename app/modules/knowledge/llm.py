"""Answer-generation providers: one small interface, a fake and a Gemini client."""

import asyncio
import re
from functools import lru_cache
from typing import Protocol

from app.core.config import settings

NO_ANSWER = "I don't know based on the provided documents."


class LLMError(Exception):
    """Answer generation failed. The message is safe to show to users."""


class LLMProvider(Protocol):
    async def generate(self, system: str, prompt: str) -> str: ...


class FakeLLMProvider:
    """Offline stand-in for tests and local development. NOT for production.

    It answers with the start of the first context passage, or says it does not know
    when the prompt contains no context.
    """

    async def generate(self, system: str, prompt: str) -> str:
        match = re.search(
            r"<context>\s*\[1\][^\n]*\n(.+?)(?:\n\n\[2\]|\n</context>)",
            prompt,
            re.DOTALL,
        )
        if not match:
            return NO_ANSWER
        return "According to the documents: " + match.group(1).strip()[:300]


_MAX_ATTEMPTS = 3
_RETRYABLE_CODES = {429, 500, 502, 503, 504}
_TIMEOUT_SECONDS = 45
_UNAVAILABLE = "The AI service is unavailable or rate limited. Try again later."


class GeminiLLMProvider:
    def __init__(self, api_key: str, model: str) -> None:
        if not api_key:
            raise LLMError("GEMINI_API_KEY is not set")
        if not model:
            raise LLMError("GEMINI_LLM_MODEL is not set")
        from google import genai  # imported lazily so tests never need the library

        self._client = genai.Client(api_key=api_key)
        self._model = model

    async def generate(self, system: str, prompt: str) -> str:
        from google.genai import errors, types

        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=0.2,
            # Generous, because some models count their internal reasoning in this limit.
            max_output_tokens=2048,
        )
        for attempt in range(_MAX_ATTEMPTS):
            try:
                response = await asyncio.wait_for(
                    self._client.aio.models.generate_content(
                        model=self._model, contents=prompt, config=config
                    ),
                    timeout=_TIMEOUT_SECONDS,
                )
                text = (response.text or "").strip()
                if not text:
                    raise LLMError("The AI service did not return an answer")
                return text
            except LLMError:
                raise
            except errors.APIError as exc:
                if exc.code in _RETRYABLE_CODES and attempt < _MAX_ATTEMPTS - 1:
                    await asyncio.sleep(2**attempt)  # back off: 1s, 2s
                    continue
                raise LLMError(_UNAVAILABLE) from exc
            except Exception as exc:
                raise LLMError(_UNAVAILABLE) from exc
        raise LLMError(_UNAVAILABLE)


@lru_cache
def get_llm_provider() -> LLMProvider:
    if settings.llm_provider == "gemini":
        return GeminiLLMProvider(settings.gemini_api_key, settings.gemini_llm_model)
    if settings.llm_provider == "fake":
        return FakeLLMProvider()
    raise LLMError(f"Unknown LLM provider: {settings.llm_provider}")
