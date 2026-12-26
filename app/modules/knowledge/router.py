import math
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import settings
from app.core.ratelimit import ai_limiter
from app.core.security import TokenData
from app.modules.auth.dependencies import ActiveMember
from app.modules.documents.embeddings import EmbeddingError
from app.modules.knowledge import service
from app.modules.knowledge.llm import LLMError
from app.modules.knowledge.retrieval import search_chunks
from app.modules.knowledge.schemas import (
    AskRequest,
    AskResponse,
    SearchHit,
    SearchRequest,
    SearchResponse,
    Source,
)

router = APIRouter(tags=["knowledge"])

_SNIPPET_LENGTH = 300


async def limit_ai_requests(member: ActiveMember) -> TokenData:
    """Search and ask call paid AI services, so each workspace gets a request budget."""
    wait = ai_limiter.hit(str(member.tenant_id), settings.ai_requests_per_minute, 60)
    if wait is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many requests. Please try again shortly.",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )
    return member


AiMember = Annotated[TokenData, Depends(limit_ai_requests)]


def _unavailable(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))


@router.post("/search", response_model=SearchResponse)
async def search(body: SearchRequest, member: AiMember) -> SearchResponse:
    """Find the document passages most similar to a query. Useful for debugging answers."""
    try:
        hits = await search_chunks(member.tenant_id, body.query, body.limit)
    except EmbeddingError as exc:
        raise _unavailable(exc) from None
    return SearchResponse(
        hits=[
            SearchHit(
                document_id=h.document_id,
                filename=h.filename,
                chunk_index=h.chunk_index,
                content=h.content,
                score=h.score,
            )
            for h in hits
        ]
    )


@router.post("/ask", response_model=AskResponse)
async def ask(body: AskRequest, member: AiMember) -> AskResponse:
    """Answer a question using only this workspace's documents, with sources."""
    try:
        result = await service.ask_question(member.tenant_id, body.question)
    except (EmbeddingError, LLMError) as exc:
        raise _unavailable(exc) from None
    return AskResponse(
        answer=result.answer,
        answered=result.answered,
        sources=[
            Source(
                document_id=h.document_id,
                filename=h.filename,
                chunk_index=h.chunk_index,
                snippet=h.content[:_SNIPPET_LENGTH],
                score=h.score,
            )
            for h in result.sources
        ],
    )
