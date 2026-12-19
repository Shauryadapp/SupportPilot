# ADR 0004: Embedding provider interface and background ingestion

**Status:** Accepted

## Context
Uploaded documents must be turned into searchable chunks: extract text, split it,
embed each chunk with an AI model, and store the vectors. Embedding models are
external services that change, cost money, have rate limits and need API keys. Tests
and CI must not depend on them, and an upload request must not block while chunks are
being embedded.

## Decision
1. **A small `EmbeddingProvider` interface** (`embed_documents`, `embed_query`). Two
   implementations: `GeminiEmbeddingProvider` for real use (retries with backoff on
   rate limits and server errors) and `FakeEmbeddingProvider`, a deterministic offline
   version built from hashed words, so related texts really are closer than unrelated
   ones. Tests and CI use the fake. The app refuses to start in production with the
   fake provider, or with `gemini` selected and no key.
2. **Vectors are fixed at 768 dimensions** and normalized. This fits pgvector's HNSW
   index limit and keeps storage small. Changing the embedding model's dimension later
   requires a migration and re-embedding every chunk.
3. **Ingestion runs as a background task** after the upload returns `202 Accepted`
   with status `pending`. The document moves through `processing` to `ready` or
   `failed`, and clients poll `GET /documents/{id}`. No database transaction is held
   open while waiting for the embedding API. Failures store a user-safe message;
   details go only to the log.
4. **Uploads are untrusted input:** the type comes from the file extension (never the
   client's header), PDFs must start with the PDF signature, and size, page, chunk
   and per-workspace document limits bound cost and abuse.

## Consequences
**Pros:** fast, free, deterministic tests; providers can be swapped without touching
the rest of the app; uploads stay responsive.

**Cons:** an in-process background task is lost if the server restarts mid-ingestion,
leaving a document stuck in `processing`. Phase 5 moves ingestion behind a message
queue with workers, retries and a recovery job. The fake provider only approximates
real semantic similarity, so retrieval quality must be judged with the real provider.

## Alternatives considered
- **Calling the provider directly from the upload handler:** simpler, but slow requests
  and hard to test without a key.
- **Running embeddings locally (sentence-transformers):** free and private, but needs
  far more memory than small free hosting tiers provide.
- **A queue and workers now:** the right end state, but it adds infrastructure before the
  feature itself is proven. The ingestion function is written so it can move unchanged.