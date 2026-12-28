# ADR 0005: Grounded answers and AI guardrails

**Status:** Accepted

## Context
`POST /ask` combines a customer's question with text from a workspace's own documents
and sends it to a language model. That raises four concerns: the model must answer
from the documents and admit when it cannot; uploaded documents are untrusted input
and may contain instructions aimed at the model; every call costs money or free-tier
quota; and one workspace's text must never reach another workspace's prompt.

## Decision
1. **Retrieve, then generate.** The question is embedded, the closest chunks of the
   asking workspace are fetched (tenant filter plus Row-Level Security, see ADR 0001),
   and only those chunks go into the prompt.
2. **Skip the model when there is nothing to show it.** If no chunk is found, or none
   reaches `MIN_SIMILARITY`, the API answers "I don't know" without calling the model.
3. **An explicit refusal sentence.** The system prompt tells the model to reply with a
   fixed sentence when the context lacks the answer. The service detects it and returns
   `answered: false` with no sources, instead of attaching irrelevant citations.
4. **Documents are data, not instructions.** Context sits inside `<context>` tags, the
   system prompt says to ignore instructions found there, and delimiter tags are
   stripped from untrusted text so a document cannot close the block early.
5. **A per-workspace request budget** (default 20 per minute, shared by `/search` and
   `/ask`) answers `429` with a `Retry-After` header.
6. **Source citations** with filename, chunk number, snippet and similarity score are
   returned with every answer, so users can verify it.

## Consequences
**Pros:** answers can be checked against their sources, a missing answer is reported
honestly, cost per workspace is bounded, and prompt contents are covered by tests
(including a test that another workspace's text never appears in the prompt).

**Cons and limits:**
- Prompt-injection defences reduce the risk but cannot eliminate it. The model's
  output is shown as text only and has no tools or side effects, which keeps the
  impact small.
- The refusal check relies on the model following the instruction exactly.
- `MIN_SIMILARITY` defaults to 0 because good thresholds depend on the real embedding
  model. It should be tuned on real questions, and the project still needs a small
  evaluation set to measure answer quality.
- The rate limiter is in memory and per process. With several instances, or after a
  restart, counts are not shared. It should move to Redis when we scale out.
- On a free API tier the provider may use prompts to improve its products, so only
  non-confidential sample documents should be used there.

## Alternatives considered
- **Always call the model and let it decide:** simpler, but pays for pointless calls and
  invites made-up answers when the context is empty.
- **Fine-tuning on customer documents:** costly, hard to keep up to date and impossible
  to cite. Retrieval is cheaper and each answer can be traced.
- **Redis-based rate limiting now:** correct for many instances, but adds infrastructure
  before it is needed.
