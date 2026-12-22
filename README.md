# Eshbelia CRM · نظام إشبيلية لإدارة المبيعات

A real estate CRM for **Eshbelia Real Estate Development**: projects and unit inventory, leads and pipeline, reservations and contracts, payment plans and collections, brokers, and reports. The UI is Arabic first, with full RTL support and English as a second language. Amounts are in EGP and times in Africa/Cairo.

> **Status:** Phase 0 (scaffold) is done. See [docs/PLAN.md](docs/PLAN.md) for the approved schema, ERD and phase plan.

## Quick start

Requirements: Docker Desktop (with Compose v2.24+).

```bash
cp .env.example .env        # optional: compose falls back to .env.example
docker compose up --build
```

| Service | URL |
|---|---|
| Web app | http://localhost:3000 (opens `/ar`) |
| API docs (OpenAPI) | http://localhost:8000/docs |
| Health | http://localhost:8000/health |
| Mailpit (dev email) | http://localhost:8025 |

`docker-compose.override.yml` is applied automatically in development. It adds API hot reload, exposes Postgres and Redis on localhost, and runs Mailpit. For a production-like run, use `docker compose -f docker-compose.yml up --build`.

## Architecture

```mermaid
flowchart LR
    browser["Browser<br/>(staff app · broker portal)"]
    bots["Website forms<br/>WhatsApp bot"]

    subgraph compose["docker compose"]
        web["web<br/>Next.js 14 · RTL/i18n<br/>same-origin /api proxy"]
        api["api<br/>FastAPI · SQLAlchemy 2<br/>routers → services → repositories"]
        worker["worker<br/>Celery"]
        beat["beat<br/>Celery scheduler"]
        db[("db<br/>PostgreSQL 16")]
        redis[("redis<br/>broker · cache · rate limits")]
        storage[["storage volume<br/>contracts, receipts"]]
    end

    smtp["SMTP<br/>(Mailpit in dev)"]

    browser --> web --> api
    bots -->|API key + HMAC| api
    api --> db
    api --> redis
    api --> storage
    beat --> redis
    redis --> worker
    worker --> db
    worker --> smtp
```

- **Backend** (`backend/`): FastAPI on Python 3.12, async SQLAlchemy 2 with the psycopg 3 driver, and Alembic. Code is organised as vertical modules under `app/modules/<module>/`, each with `router`, `service`, `repository`, `models` and `schemas`. Errors use RFC 7807 `application/problem+json` with a stable `code`. Logs are structured JSON with a request id.
- **Frontend** (`frontend/`): Next.js 14 App Router, TypeScript, Tailwind and shadcn/ui, TanStack Query and next-intl. Every route is under `/[locale]` (`ar` by default, `en`). The browser talks only to `/api/*`, which the Next.js server forwards to the API.
- **Jobs**: Celery worker and beat run on Redis. Hold auto-release, overdue installments and penalties, and reminders are added in later phases.

## Development

The Makefile needs GNU make (Git Bash, WSL, or `winget install ezwinports.make`). Each target is a short command you can also run directly.

```bash
make help              # list targets
make up                # start the stack
make test              # backend unit tests (no services needed)
make test-integration  # + integration tests against the running db/redis
make lint typecheck    # ruff + eslint, mypy --strict + tsc, i18n key check
make migration m="..." # autogenerate an Alembic migration
make web-dev           # Next.js dev server on :3000 (API must be up)
```

Backend tooling uses [uv](https://docs.astral.sh/uv/): run `cd backend && uv sync` to set up, then `uv run pytest`.

## Repository layout

```
backend/    FastAPI app, Alembic migrations, Celery workers, tests
frontend/   Next.js app, translations (messages/ar.json, en.json)
docs/       PLAN.md (schema, ERD, phases), architecture notes
.github/    CI: lint, type-check, tests, migrations up/down, image builds
```

## API conventions

- All endpoints live under `/api/v1`, except `/health` (readiness, which checks the database and Redis) and `/health/live` (liveness).
- Errors look like this:
  ```json
  { "type": "https://errors.eshbelia.local/unit-not-available", "title": "Unit is not available",
    "status": 409, "code": "UNIT_NOT_AVAILABLE", "detail": "…", "instance": "/api/v1/…",
    "request_id": "…", "errors": [] }
  ```
- Every response carries `X-Request-ID`. If you send a well-formed one, it is reused.
