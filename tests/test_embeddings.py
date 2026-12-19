import math

import pytest

from app.models import EMBEDDING_DIMENSIONS
from app.modules.documents.embeddings import (
    EmbeddingError,
    FakeEmbeddingProvider,
    GeminiEmbeddingProvider,
    get_embedding_provider,
)


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


async def test_vectors_have_the_stored_size_and_unit_length():
    provider = FakeEmbeddingProvider()
    [vector] = await provider.embed_documents(["how do refunds work"])

    assert len(vector) == EMBEDDING_DIMENSIONS
    assert math.isclose(math.sqrt(sum(v * v for v in vector)), 1.0, rel_tol=1e-9)


async def test_same_text_always_gives_the_same_vector():
    provider = FakeEmbeddingProvider()
    first = await provider.embed_query("opening hours")
    second = await provider.embed_query("opening hours")
    assert first == second


async def test_documents_and_queries_share_one_space():
    provider = FakeEmbeddingProvider()
    [as_document] = await provider.embed_documents(["opening hours"])
    as_query = await provider.embed_query("opening hours")
    assert _cosine(as_document, as_query) == pytest.approx(1.0)


async def test_related_text_is_closer_than_unrelated_text():
    provider = FakeEmbeddingProvider()
    query = await provider.embed_query("how long do refunds take")
    refund, shipping = await provider.embed_documents(
        [
            "Refunds take five business days to arrive.",
            "We ship parcels with a tracked courier service.",
        ]
    )
    assert _cosine(query, refund) > _cosine(query, shipping)


async def test_empty_text_still_gives_a_usable_vector():
    [vector] = await FakeEmbeddingProvider().embed_documents([""])
    assert len(vector) == EMBEDDING_DIMENSIONS
    assert math.isclose(sum(v * v for v in vector), 1.0)


def test_default_provider_is_the_fake_one():
    get_embedding_provider.cache_clear()
    assert isinstance(get_embedding_provider(), FakeEmbeddingProvider)


def test_gemini_provider_requires_an_api_key():
    with pytest.raises(EmbeddingError):
        GeminiEmbeddingProvider("", "some-model")
