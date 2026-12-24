# Eshbelia CRM: common tasks.
# On Windows, run from Git Bash or WSL with GNU make (`winget install ezwinports.make`),
# or copy the commands below into PowerShell.

COMPOSE ?= docker compose
API     := $(COMPOSE) exec api

.DEFAULT_GOAL := help
.PHONY: help up up-prod down logs ps build migrate migration seed admin shell psql \
        test test-integration lint format typecheck check web-dev web-lint web-typecheck e2e openapi clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ---------- Stack ----------
up: ## Build and start the full stack (dev overrides, detached)
	$(COMPOSE) up --build -d

up-prod: ## Start production-like stack (no dev overrides)
	$(COMPOSE) -f docker-compose.yml up --build -d

down: ## Stop the stack
	$(COMPOSE) down

logs: ## Follow logs (S=service to filter, e.g. make logs S=api)
	$(COMPOSE) logs -f $(S)

ps: ## List running services
	$(COMPOSE) ps

build: ## Build all images
	$(COMPOSE) build

# ---------- Database ----------
migrate: ## Apply migrations
	$(API) alembic upgrade head

migration: ## Create a migration: make migration m="add units"
	$(API) alembic revision --autogenerate -m "$(m)"

seed: ## Load demo data (staff, teams, projects, leads, sales, payments, brokers)
	$(API) python -m scripts.seed

admin: ## Create the first admin: make admin EMAIL=you@company.com NAME="الاسم"
	$(API) python -m scripts.create_admin --email "$(EMAIL)" --name-ar "$(NAME)"

shell: ## Python shell inside the API container
	$(API) python

psql: ## psql into the database
	$(COMPOSE) exec db sh -c 'psql -U $$POSTGRES_USER -d $$POSTGRES_DB'

# ---------- Backend quality ----------
test: ## Backend unit tests (fast, no services needed)
	cd backend && uv run pytest

test-integration: ## Backend unit + integration tests (needs `make up` for db/redis)
	cd backend && INTEGRATION=1 POSTGRES_HOST=localhost REDIS_URL=redis://localhost:6379/0 uv run pytest --cov

lint: ## Lint backend (ruff) and frontend (eslint)
	cd backend && uv run ruff check . && uv run ruff format --check .
	cd frontend && npm run lint

format: ## Auto-format backend
	cd backend && uv run ruff check --fix . && uv run ruff format .

typecheck: ## Type-check backend (mypy) and frontend (tsc)
	cd backend && uv run mypy
	cd frontend && npm run typecheck && npm run check:i18n

check: lint typecheck test ## Lint, types and unit tests, locally

# ---------- Frontend ----------
web-dev: ## Run Next.js dev server locally (API must be up)
	cd frontend && npm run dev

e2e: ## Playwright against the running, seeded stack (password from .env); reseed after
	cd frontend && E2E_PASSWORD="$${E2E_PASSWORD:-$$(grep '^SEED_USER_PASSWORD=' ../.env | cut -d= -f2-)}" npx playwright test

openapi: ## Regenerate frontend API types from the running API
	cd frontend && npm run gen:api

clean: ## Stop the stack and delete volumes (DESTROYS local data)
	$(COMPOSE) down -v
