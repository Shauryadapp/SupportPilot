"""Embedding providers: one small interface, a fake for tests and a Gemini client.

Everything else in the app depends only on EmbeddingProvider, so switching provider
is a settings change plus (at most) one new class here.
"""

import asyncio
import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

from app.core.config import settings
from app.models import EMBEDDING_DIMENSIONS


class EmbeddingError(Exception):
    """Embedding failed. The message is safe to show to users."""


class EmbeddingProvider(Protocol):
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        # A zero vector has no direction, which breaks cosine similarity.
        unit = [0.0] * len(vector)
        unit[0] = 1.0
        return unit
    return [v / norm for v in vector]


class FakeEmbeddingProvider:
    """Deterministic offline embeddings built from hashed words.

    Texts that share words get similar vectors, so retrieval tests behave sensibly
    without any network call or API key. It is NOT for production use.
    """

    @staticmethod
    def _embed(text: str) -> list[float]:
        vector = [0.0] * EMBEDDING_DIMENSIONS
        for token in re.findall(r"\w+", text.lower()):
            digest = hashlib.md5(token.encode(), usedforsecurity=False).digest()
            vector[int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSIONS] += 1.0
        return _normalize(vector)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


_BATCH_SIZE = 100
_MAX_ATTEMPTS = 4
_RETRYABLE_CODES = {429, 500, 502, 503, 504}
_UNAVAILABLE = "The embedding service is unavailable or rate limited. Try again later."


class GeminiEmbeddingProvider:
    """Embeddings from the Gemini API, reduced to our column size and normalized."""

    def __init__(
        self, api_key: str, model: str, dimensions: int = EMBEDDING_DIMENSIONS
    ) -> None:
        if not api_key:
            raise EmbeddingError("GEMINI_API_KEY is not set")
        from google import genai  # imported lazily so tests never need the library

        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._dimensions = dimensions

    async def _embed_batch(self, texts: list[str], task_type: str) -> list[list[float]]:
        from google.genai import errors, types

        config = types.EmbedContentConfig(
            task_type=task_type, output_dimensionality=self._dimensions
        )
        for attempt in range(_MAX_ATTEMPTS):
            try:
                result = await self._client.aio.models.embed_content(
                    model=self._model, contents=texts, config=config
                )
                return [_normalize(list(e.values)) for e in result.embeddings]
            except errors.APIError as exc:
                retryable = exc.code in _RETRYABLE_CODES
                if retryable and attempt < _MAX_ATTEMPTS - 1:
                    await asyncio.sleep(2**attempt)  # back off: 1s, 2s, 4s
                    continue
                raise EmbeddingError(_UNAVAILABLE) from exc
            except Exception as exc:
                raise EmbeddingError(_UNAVAILABLE) from exc
        raise EmbeddingError(_UNAVAILABLE)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _BATCH_SIZE):
            batch = texts[start : start + _BATCH_SIZE]
            vectors.extend(await self._embed_batch(batch, "RETRIEVAL_DOCUMENT"))
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed_batch([text], "RETRIEVAL_QUERY"))[0]


@lru_cache
def get_embedding_provider() -> EmbeddingProvider:
    if settings.embedding_provider == "gemini":
        return GeminiEmbeddingProvider(
            settings.gemini_api_key, settings.gemini_embedding_model
        )
    if settings.embedding_provider == "fake":
        return FakeEmbeddingProvider()
    raise EmbeddingError(f"Unknown embedding provider: {settings.embedding_provider}")
