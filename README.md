# SupportPilot

**A multi-tenant, AI-powered customer support platform built with FastAPI, PostgreSQL, and a production-style DevOps pipeline.**

![CI](https://github.com/Shauryadapp/supportpilot/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.12-blue)
![License](https://img.shields.io/badge/license-MIT-green)

Companies sign up, upload their documentation, and embed a chat widget on their website. An AI assistant answers customer questions from the company's own knowledge base (RAG). When the AI can't help, the conversation is handed off live to a human agent. Every company's data is strictly isolated from every other company's.

> **Project status:** Phase 1 (database foundation and multi-tenant isolation) is complete. Later phases are listed in the [roadmap](#roadmap). This README describes both what exists today and what is planned, and clearly marks which is which.

---

## Table of contents

- [Why this project exists](#why-this-project-exists)
- [Features](#features)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [How multi-tenancy works](#how-multi-tenancy-works)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [API overview](#api-overview)
- [Running the tests](#running-the-tests)
- [CI pipeline](#ci-pipeline)
- [Configuration](#configuration)
- [Architecture decisions](#architecture-decisions)
- [Roadmap](#roadmap)
- [Deployment plan](#deployment-plan)
- [Security notes](#security-notes)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [License](#license)

---

## Why this project exists

SupportPilot is a capstone project designed to demonstrate end-to-end engineering rather than isolated skills. It covers backend API design, relational and vector databases, event-driven architecture, real-time communication, AI integration, billing, containers, infrastructure as code, CI/CD, and observability, all in one coherent product.

## Features

| Feature | Status |
|---|---|
| Multi-tenant data model (tenants, users, memberships, roles) | Done |
| Row-Level Security isolation enforced by PostgreSQL | Done |
| Tenant-scoped database sessions | Done |
| Automated tenant-isolation tests | Done |
| Database migrations with Alembic | Done |
| CI pipeline (lint, migrate, test, build, vulnerability scan) | Done |
| Runnable FastAPI app with a `/health` endpoint | Done |
| Signup (user, workspace, owner membership) | Done |
| Workspace-scoped login with JWT | Done |
| Current-user dependency, role checks and `GET /auth/me` | Done |
| Tickets API: create, list (pagination, status filter), update, delete with roles | Done |
| API keys for the chat widget | Planned (Phase 4) |
| Document upload (.txt, .md, .pdf), text extraction, chunking, embeddings, background ingestion | Done |
| Similarity search and AI answers with sources (`/search`, `/ask`), "I don't know" handling, per-workspace rate limit | Done |
| Real-time chat and human handoff (WebSockets) | Planned (Phase 4) |
| Event-driven services (message queue, workers) | Planned (Phase 5) |
| Stripe subscriptions and usage metering | Planned (Phase 6) |
| Cloud deployment with Terraform | Planned (Phase 7) |
| Observability and load testing | Planned (Phase 8) |

## Architecture

The target architecture is shown below. The project starts as a **modular monolith** and services are extracted along the module boundaries once there is a real reason to do so.

```mermaid
flowchart LR
    W[Chat widget / Dashboard] --> G[API gateway]
    G --> A[Auth and tenants]
    G --> T[Tickets]
    G --> C[Realtime chat]
    G --> R[RAG service]
    A --> DB[(PostgreSQL + pgvector)]
    T --> DB
    R --> DB
    C --> RD[(Redis)]
    U[Document upload] --> Q[[Message queue]]
    Q --> I[Ingestion workers]
    I --> DB
    I --> S3[(Object storage)]
    R --> LLM[LLM API]
    B[Billing and usage] --> Q
```

Only the database layer, migrations, and tests are implemented today.

## Tech stack

| Layer | Used now | Planned |
|---|---|---|
| Language and API | Python 3.12, FastAPI | Pydantic v2 models, versioned API routers |
| Database | PostgreSQL 16, SQLAlchemy 2.0 (async), asyncpg | pgvector |
| Migrations | Alembic | |
| Config | pydantic-settings | |
| Auth | Argon2 password hashing, PyJWT | API keys |
| Testing | pytest, pytest-asyncio, pytest-cov | k6 load tests |
| Code quality | Ruff (lint and format) | pre-commit hooks |
| Containers | Docker | docker-compose, Kubernetes manifests |
| CI/CD | GitHub Actions, Trivy image scanning | Staging and production deploys |
| Cache and realtime | | Redis, WebSockets |
| Messaging | | RabbitMQ or Redis Streams |
| AI | pypdf, pgvector search, Gemini embeddings and answers (or offline fakes for tests) | Evaluation set, answer-quality tuning |
| Payments | | Stripe (test mode) |
| Cloud and IaC | | AWS, Terraform |
| Observability | | OpenTelemetry, Prometheus, Grafana, Sentry |

## How multi-tenancy works

SupportPilot uses **one shared database and one shared schema**. Every tenant-owned table (`memberships`, `api_keys`, `tickets`) has a `tenant_id` column. Isolation is enforced in two layers:

1. **Application layer:** all tenant-scoped work happens inside `tenant_session(tenant_id)`.
2. **Database layer:** PostgreSQL Row-Level Security (RLS) policies only allow a row to be seen or written if its `tenant_id` matches the `app.tenant_id` setting of the current transaction.

```python
from app.db.session import tenant_session

async with tenant_session(tenant_id) as session:
    tickets = (await session.scalars(select(Ticket))).all()
    # Only this tenant's tickets are returned, even without a WHERE clause.
```

Key details:

- The setting is applied with `set_config('app.tenant_id', ..., true)`, which is **transaction-local**, so a tenant can never leak into the next request that reuses a pooled connection.
- If no tenant is set, **no rows are visible**.
- Writes are protected too: inserting a row for a different tenant is rejected by the database (`WITH CHECK`).
- The app connects as `app_user`, a non-superuser role. **Superusers and table owners bypass RLS**, so the runtime must never use the admin account.
- `users` and `tenants` are global tables. A user can belong to several tenants through `memberships`, which stores the user's role (`owner`, `admin`, `agent`) per tenant.

Full reasoning and rejected alternatives are in [ADR 0001](docs/adr/0001-multi-tenancy.md).

## Project structure

```
supportpilot/
├── app/
│   ├── main.py                  # FastAPI app and router wiring
│   ├── core/
│   │   ├── config.py            # Settings loaded from environment variables
│   │   ├── ratelimit.py         # In-memory sliding-window rate limiter
│   │   └── security.py          # Argon2 hashing and JWT helpers
│   ├── db/
│   │   └── session.py           # Engine, sessions, tenant_session()
│   ├── models.py                # SQLAlchemy models
│   └── modules/
│       ├── auth/                # schemas, service, router, dependencies
│       ├── tickets/             # schemas, service, router
│       ├── documents/           # extract, chunking, embeddings, service, router
│       └── knowledge/           # retrieval, LLM providers, ask service, router
├── migrations/
│   ├── env.py                   # Alembic async environment
│   └── versions/
│       └── 0001_initial_schema_with_rls.py
├── tests/
│   ├── test_tenant_isolation.py # Proves tenant isolation
│   ├── test_security.py         # Hashing and token tests
│   ├── test_signup.py
│   ├── test_login.py
│   ├── test_current_user.py
│   ├── test_tickets.py
│   ├── test_documents.py
│   ├── test_chunking.py
│   ├── test_extract.py
│   ├── test_embeddings.py
│   ├── test_vector_storage.py
│   ├── test_startup_checks.py
│   ├── test_search.py
│   ├── test_ask.py
│   ├── test_llm.py
│   ├── test_ratelimit.py
│   ├── helpers.py               # shared test helpers
│   └── test_health.py
├── scripts/
│   └── smoke_test.py            # End-to-end check against a running server
├── docs/adr/                    # Architecture decision records
├── .github/workflows/ci.yml     # CI pipeline
├── alembic.ini
├── pytest.ini
├── Dockerfile
├── requirements.txt
├── requirements-dev.txt
└── .env.example
```

Planned modules (auth, tenants, tickets, ingestion, rag, chat) will live under `app/modules/`, each one a future service boundary.

## Getting started

### Prerequisites

- Python 3.12
- Docker (to run PostgreSQL locally)
- Git

### 1. Clone and create a virtual environment

```bash
git clone https://github.com/Shauryadapp/supportpilot.git
cd supportpilot
python -m venv .venv
```

Activate it:

```bash
# macOS / Linux
source .venv/bin/activate

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
pip install -r requirements.txt -r requirements-dev.txt
```

### 2. Start PostgreSQL

```bash
docker run -d --name sp-db -p 5432:5432 -v sp-data:/var/lib/postgresql/data \
  -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=app pgvector/pgvector:pg16
```

Wait a few seconds for the database to accept connections.

### 3. Configure the environment

Settings are read from a `.env` file (git-ignored) in the project root. Copy the example once:

```bash
# macOS / Linux
cp .env.example .env
```

```powershell
# Windows (PowerShell)
Copy-Item .env.example .env
```

Two database URLs are used on purpose. See [Configuration](#configuration). The defaults in
`.env.example` match the Docker command above, so you normally only need to change
`JWT_SECRET`. Variables exported in your shell take priority over `.env`, which is how CI
supplies its own values.

### 4. Create the schema

```bash
alembic upgrade head
```

This creates all tables, enables Row-Level Security on the tenant-owned tables, and creates the limited `app_user` role.

### 5. Run the API

```bash
uvicorn app.main:app --reload
```

Open <http://localhost:8000/health> to see `{"status": "ok"}`, and <http://localhost:8000/docs> for the interactive API documentation.

## API overview

With the server running (see [Getting started](#getting-started)), the interactive docs are at <http://127.0.0.1:8000/docs>.

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness check |
| POST | `/api/v1/auth/signup` | Create a user, a workspace and an owner membership. Returns a JWT. |
| POST | `/api/v1/auth/login` | Sign in to a workspace with email, password and workspace slug. Returns a JWT. |
| GET | `/api/v1/auth/me` | Profile of the signed-in user and workspace. Requires `Authorization: Bearer <token>`. |
| POST | `/api/v1/tickets` | Create a ticket in your workspace. |
| GET | `/api/v1/tickets` | List tickets. Query: `status`, `limit` (1-100), `offset`. Newest first. |
| GET | `/api/v1/tickets/{id}` | Get one ticket. |
| PATCH | `/api/v1/tickets/{id}` | Update subject, body, status or assignee. Only sent fields change. |
| DELETE | `/api/v1/tickets/{id}` | Delete a ticket. Owners and admins only. |
| POST | `/api/v1/documents` | Upload a `.txt`, `.md` or `.pdf` file (multipart field `file`). Returns `202`; processing continues in the background. Owners and admins only. |
| GET | `/api/v1/documents` | List documents with their status (`pending`, `processing`, `ready`, `failed`). |
| GET | `/api/v1/documents/{id}` | One document. Poll this until `ready` or `failed`. |
| DELETE | `/api/v1/documents/{id}` | Delete a document and its chunks. Owners and admins only. |
| POST | `/api/v1/search` | Find the document passages most similar to a query. Body: `query`, optional `limit` (1-20). |
| POST | `/api/v1/ask` | Ask a question. Returns an `answer`, whether it was `answered`, and the `sources` used. Search and ask share a per-workspace budget (`429` when exceeded). |

Example:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/signup \
  -H "Content-Type: application/json" \
  -d '{"email":"owner@example.com","password":"a-good-password","tenant_name":"Acme Support","tenant_slug":"acme-support"}'
```

Login failures always return the same `401` message, whatever part was wrong. A ticket that belongs to another workspace returns `404`, exactly as if it did not exist.

## Running the tests

```bash
pytest
```

The suite currently verifies that:

1. A tenant only sees its own tickets.
2. A session with no tenant context sees nothing.
3. A tenant cannot write a row belonging to another tenant.
4. The `/health` endpoint returns `{"status": "ok"}`.

With coverage:

```bash
pytest --cov=app --cov-report=term-missing
```

Lint and format checks (also run in CI):

```bash
ruff check .
ruff format --check .
```

### Smoke test against a running server

`scripts/smoke_test.py` walks through every API against a live server: signup, login,
the current-user endpoint, the full ticket life cycle, document upload, search and
asking a question, and checks that one workspace cannot read, edit or delete another
workspace's tickets or documents. It creates throwaway
workspaces with random names, so it is safe to run repeatedly.

```bash
uvicorn app.main:app --reload                       # terminal 1
python scripts/smoke_test.py                        # terminal 2
python scripts/smoke_test.py https://your-app.onrender.com   # against a deployment
```

It prints PASS or FAIL for each check and exits with a non-zero code if anything fails.

## CI pipeline

Defined in `.github/workflows/ci.yml` and run on every push to `main` and every pull request.

| Job | Steps |
|---|---|
| `test` | Start PostgreSQL (pgvector image), install dependencies, lint and format check, run migrations, run tests with an 80% coverage gate |
| `docker` | Build the Docker image, scan it with Trivy, fail on HIGH or CRITICAL vulnerabilities |

Migrations run as the privileged role while the tests run as `app_user`, so the tests exercise Row-Level Security exactly as production would.

## Configuration

| Variable | Used by | Purpose |
|---|---|---|
| `DATABASE_URL` | App and tests | Runtime connection as `app_user`. Row-Level Security applies. |
| `MIGRATION_DATABASE_URL` | Alembic only | Privileged connection that owns the tables and runs migrations. Defaults to a local Docker setup. |
| `EMBEDDING_PROVIDER` | App | `fake` (offline, default) or `gemini`. Production refuses `fake`. |
| `GEMINI_API_KEY` | App | Required when the provider is `gemini`. Get a free key in Google AI Studio and keep it in `.env` only. |
| `LLM_PROVIDER` | App | `fake` (offline, default) or `gemini`. Production refuses `fake`. |
| `GEMINI_LLM_MODEL` | App | Model id for answers, copied from Google AI Studio. Required when `LLM_PROVIDER=gemini`. |
| `TESTING` | App and tests | Set to `true` to disable connection pooling so each test gets fresh connections. |

Never commit a real `.env` file. It is listed in `.gitignore`.

## Architecture decisions

Significant decisions are recorded as ADRs in [`docs/adr/`](docs/adr/).

| ADR | Decision |
|---|---|
| [0001](docs/adr/0001-multi-tenancy.md) | Shared database and schema with `tenant_id` plus PostgreSQL Row-Level Security |
| [0002](docs/adr/0002-login-requires-workspace.md) | Login is scoped to a workspace slug |
| [0003](docs/adr/0003-verify-membership-on-every-request.md) | Membership and role are verified in the database on every request |
| [0004](docs/adr/0004-embedding-provider-interface-and-background-ingestion.md) | Embedding provider interface with an offline fake, and background ingestion |
| [0005](docs/adr/0005-grounded-answers-and-ai-guardrails.md) | Grounded answers, an explicit refusal, untrusted-document handling and a per-workspace request budget |

## Roadmap

- [x] **Phase 1: Foundation.** Data model, Alembic migration, Row-Level Security, tenant-scoped sessions, isolation tests, CI pipeline, runnable FastAPI skeleton with `/health`
- [x] **Phase 2: Auth and tickets.** Signup, login, database-verified membership and roles, workspace-scoped tickets CRUD with pagination and filtering
- [x] **Phase 3: AI.** Document upload and ingestion, similarity search, grounded answers with sources, "I don't know" handling and a per-workspace request budget. Still to do: tune the similarity threshold on real questions and add a small evaluation set
- [ ] **Phase 4: Real-time.** WebSocket chat, Redis pub/sub, human agent handoff, API keys for the chat widget
- [ ] **Phase 5: Event-driven architecture.** Message queue, ingestion workers, extraction of services where justified
- [ ] **Phase 6: Billing.** Stripe subscriptions and AI usage metering
- [ ] **Phase 7: Cloud and DevOps.** Docker Compose, Kubernetes manifests, Terraform for AWS, staging and production deploys through GitHub Actions
- [ ] **Phase 8: Reliability.** OpenTelemetry, Prometheus, Grafana, Sentry, k6 load tests, rate limiting, documented results

## Deployment plan

- **Quick demo:** Render (web service and managed PostgreSQL), driven by a `render.yaml` blueprint.
- **Full deployment:** AWS provisioned with Terraform (networking, container service, managed PostgreSQL, Redis, object storage), deployed by GitHub Actions through staging and production environments.

Free tiers on hosting platforms have limits such as sleeping services and expiring databases. Check each provider's current pricing and terms before relying on them.

## Security notes

- Tenant isolation is enforced by the database, not only by application code.
- The runtime role has no superuser or `BYPASSRLS` privileges.
- API keys will be stored as hashes only.
- The `app_user` password in the initial migration is for local development only. In real environments, create the role through infrastructure code with a secret from a secrets manager.
- Secrets must come from environment variables or a secrets manager, never from the repository.

## Troubleshooting

| Problem | Likely cause and fix |
|---|---|
| `pytest` cannot connect to the database | The container is still starting, or the environment variables were not set in the current terminal. |
| `KeyError` or connection errors when running Alembic | Create the `.env` file (see Getting started, step 3) and make sure the database container is running. |
| Tests pass but isolation seems missing | Tests must connect as `app_user`. Superusers bypass Row-Level Security. |
| `role "app_user" does not exist` | Run `alembic upgrade head` first. The migration creates it. |
| Port 5432 already in use | Another PostgreSQL instance is running. Stop it, or map the container to another port such as `-p 5433:5432` and update the URLs. |
| CI fails the format check | Run `ruff format .` locally and commit the result. |

## Contributing

This is a personal portfolio project, but suggestions and issues are welcome. For code changes, open a pull request, make sure `ruff` and `pytest` pass locally, and add or update an ADR for significant design decisions.

## License

MIT. See [LICENSE](LICENSE).

---

Built by [Shauryadapp](https://github.com/Shauryadapp).

Linkedin [ShauryaPathak](www.linkedin.com/in/shauryaaaapathak).