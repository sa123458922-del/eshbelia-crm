# Eshbelia CRM · نظام إشبيلية لإدارة المبيعات

A real estate CRM for **Eshbelia Real Estate Development**: projects and unit inventory, leads and pipeline, reservations and contracts, payment plans and collections, brokers, and reports. The UI is Arabic first, with full RTL support and English as a second language. Amounts are in EGP and times in Africa/Cairo.

> **Status:** all phases (0–11) are done: sign-in, roles and permissions, users, teams, settings and the audit log (Phase 1); projects, plots, land-owner partnerships, buildings, units, the availability grid and versioned price lists (Phase 2); contacts, leads, duplicate handling, scoring, round-robin assignment and the lead-capture API (Phase 3); the Kanban pipeline, lost reasons, site visits with reminders, activities, tasks and timelines (Phase 4); unit holds, reservations, contracts, discount approvals and document upload (Phase 5); payment plans, installment schedules, payments, cheques, refunds, late penalties, collections and client statements (Phase 6); broker companies and agents, commission rules, commissions and the broker portal (Phase 7); contract cancellation with refunds and commission clawback, transfer to a new buyer (تنازل) and unit handover (Phase 8); in-app and email notifications with per-user preferences (Phase 9); sales, inventory and collections dashboards with Excel exports (Phase 10); hardening, Playwright end-to-end tests and documentation (Phase 11). See [docs/PLAN.md](docs/PLAN.md) for the approved schema, ERD and phase plan.

## Quick start

Requirements: Docker Desktop (with Compose v2.24+).

```bash
cp .env.example .env        # optional: compose falls back to .env.example
docker compose up --build
```

| Service | URL |
|---|---|
| Web app | http://localhost:3000 (opens `/ar`) |
| API docs (OpenAPI) | http://localhost:8000/docs (development only) |
| Health | http://localhost:8000/health (development only) |
| Mailpit (dev email) | http://localhost:8025 |

`docker-compose.override.yml` is applied automatically in development. It adds API hot reload, publishes the API on port 8000, exposes Postgres and Redis on localhost, and runs Mailpit. For a production-like run, use `docker compose -f docker-compose.yml up --build`: there the API is reachable only through the web app's `/api` proxy.

The API applies database migrations every time it starts.

### First sign-in

The database starts empty. Either load the demo staff:

```bash
make seed     # 10 staff on @eshbelia.example, two Sadat City teams, two projects with 110 units, 31 leads, 3 broker companies, a transfer, a cancellation and a handover
```

The demo projects are ESH-D7 (Eshbelia Residence, District 7: three buildings, one of them on a plot shared with a land owner who holds six units, an active price list and a draft increase) and ESH-D4 (Eshbelia Gardens, District 4). The demo leads come from every source, include a re-inquiry and a family sharing one landline, and are routed D7 → team 1 and D4 → team 2. Each has a believable history (calls, WhatsApp messages, completed visits, stage moves); two were lost, and there are upcoming visits and follow-up tasks, one of them overdue.

The demo brokers are three Sadat City brokerages: one active with two agents, one active with one agent, and one whose agreement has ended. There is a general 2.5% commission rule and a 3% rule for the first company in District 4. The first company has three registered clients; one has signed a contract and paid enough for its commission to be eligible. The broker login `broker1@eshbelia.example` opens the broker portal.

The contract lifecycle demo: one contract was transferred to a new buyer a week ago; one was cancelled for financial hardship with a 10% deduction and half its refund paid by cheque; and the fully paid cash contract has been handed over and has a transfer request waiting for the sales director.

They all share the password in `SEED_USER_PASSWORD` (see `.env.example`); sign in as `admin@eshbelia.example`. The seed refuses to run when `APP_ENV=production`.

Or create a real first administrator. The script asks for a password (or reads `ADMIN_PASSWORD`), and the account must choose a new one at first sign-in:

```bash
make admin EMAIL=you@company.com NAME="الاسم بالعربية"
```

## Accounts, roles and sessions

- **Roles:** admin, sales director, sales manager, sales agent, broker, finance, viewer. Permissions are defined in code (`backend/app/core/permissions.py`). The API enforces them on every request, and the web app hides what a role can't use.
- **Sessions:** a 15-minute access token held only in the page's memory, plus a rotating refresh token in an httpOnly cookie. Reusing an old refresh token signs out that whole session. Signing in or out in one tab updates the user's other tabs.
- **Temporary passwords:** new accounts and admin resets get one, and the user must replace it before doing anything else. A reset signs the user out everywhere.
- **Audit:** every create, update, delete, sign-in and failed sign-in is written to an append-only log (a database trigger blocks edits), viewable at `/audit` by admins, the sales director and finance.
- **Edits never overwrite silently:** each update carries the record's `version`, and a stale one is refused with `VERSION_CONFLICT`.

Details and the reasoning behind each choice: [docs/PLAN.md §8](docs/PLAN.md#8-decisions-made-while-building-phase-1).

## Inventory and prices

- **Structure:** project → plot → building → floor → unit. A building's floors are generated from its basement, typical-floor and roof counts. Units can be added one at a time or in bulk, by designing one typical floor and copying it across levels.
- **Availability grid:** each project page shows its buildings floor by floor, coloured by unit status, with filters for status, type and bedrooms. Clicking a unit opens its details. `/units` searches every project by code, price, type and bedrooms.
- **Land-owner partnerships:** a plot can be shared with land owners. Units given to an owner as their share are taken out of sales and carry no price. Putting one back on sale needs a recorded reason.
- **Price lists:** each project has numbered versions. A draft holds pricing rules (base price per m², floor, view, type and finishing adjustments, rounding). It computes a price for every unit, and any single price can be overridden by hand. Activating a draft starts it today, archives the previous list and updates every unit's price in one transaction. Only the admin and the sales director see drafts.

## Contacts and leads

- **Phone first:** numbers are normalised to `+20…` (Arabic digits, spaces and a missing `0` or `+20` are all fine). Typing a number in a form shows at once who already has it. You can then attach the new lead to that contact or, as a manager, flag the number as shared (a family landline, for example) with a reason. Agents see only the name of the colleague handling another team's client.
- **Scoring:** every lead gets a 0–100 score with a breakdown (source, project, budget that fits the project's prices, cash, re-inquiries…) and a hot / warm / cold label. The points are a setting (`lead_scoring`).
- **Assignment:** new leads go round-robin to the members of the project's team who take leads (`lead_routing`, edited at `/lead-capture`). Agents keep the leads they enter; managers can reassign within their team, the director across teams.
- **Merge:** a duplicate contact can be merged into the right one; its leads and numbers move over and a snapshot is kept.
- **Who sees what:** agents see their own leads, managers their team's, and the director, finance and viewers all of them. Brokers see only their own company's clients, through the portal. A contact is visible to whoever can see one of its leads or created it.

### Capturing leads from the website or ads

Create an API key at `/lead-capture` (admin), then post each form submission:

```bash
curl -X POST https://crm.example.com/api/v1/public/leads \
  -H "X-API-Key: esk_…" -H "Content-Type: application/json" \
  -d '{"name": "…", "phone": "01012345678", "project_code": "ESH-D7",
       "budget_max": 2000000, "external_ref": "form-123", "message": "…",
       "utm": {"source": "facebook", "campaign": "d7-launch"}}'
```

The answer is `201 {"status": "created"}`, or `200` with `reinquiry` (added to the client's open lead for that project) or `duplicate` (the same `external_ref` again). Keys can also require an HMAC signature for server-to-server use; see [docs/PLAN.md §10](docs/PLAN.md#10-decisions-made-while-building-phase-3).

## Pipeline and follow-up

- **Kanban** (`/pipeline`): one column per stage. Drag a card, or use its menu, to move a lead. Reservation, contract and won are locked: leads get there only through holds, reservations and contracts. Dropping a card on lost asks for a reason.
- **Lead timeline:** every call, WhatsApp, meeting, email, note, task, web inquiry, stage move, site visit and edit, newest first, with a form to log what just happened or add a follow-up task. Contacts show the same timeline across their leads.
- **Site visits:** book, reschedule, complete, mark no-show or cancel from the lead page. Agents can't be double-booked by accident, and they get a reminder a day and an hour before.
- **Agenda** (`/agenda`): today's and upcoming visits and open tasks, with overdue ones first; managers can see their team's.
- **Automatic moves:** a logged conversation moves a new lead to contacted, and a completed visit moves it to site visit.

Details: [docs/PLAN.md §11](docs/PLAN.md#11-decisions-made-while-building-phase-4).

## Holds, reservations and contracts

- **Hold** a unit for a client for a short time (48 hours by default, per project), from the unit's drawer or the lead's Sale card. It frees itself when the time runs out.
- **Reserve** with a deposit: the price is frozen and the reservation stays valid for the project's reservation period (14 days by default). Extend or cancel it from `/reservations`.
- **Contract:** draft it from a reservation or directly, with co-buyers and their shares. A discount above the agent's limit waits in `/approvals` for a manager whose limit covers it; then the contract can be signed. Signing marks the unit contracted and the lead won.
- **One unit, one sale:** the unit's status is kept in step with its holder by database triggers, and two people clicking the same unit at once can't both get it.
- **Documents:** upload signed contracts, receipts and IDs (PDF or images, up to 20 MB) to contracts, reservations, contacts, units and plots.

Details: [docs/PLAN.md §12](docs/PLAN.md#12-decisions-made-while-building-phase-5).

## Payments and collections

- **Payment plans** (`/payment-plans`): cash, installments (down payment %, count, frequency, first due date) or a custom list of lines, each with a maintenance-deposit %. A plan can be offered in every project or in one.
- **Schedule:** a contract can't be signed without a plan. Choosing one on the contract page builds the installments from the net price and the maintenance deposit; the schedule is fixed at signing.
- **Deposit:** the reservation deposit is recorded as a receipt (`ESH-P-…`) when the unit is reserved, and pays the first installments when the contract is signed. A cancelled or expired reservation's deposit can be refunded from `/reservations`.
- **Payments:** Finance records cash, transfers, cards, InstaPay or cheques on the contract page; each payment settles the oldest open lines first. A cheque counts once it clears; a bounce reopens what it paid. Mistakes are fixed with a reversal receipt, never by editing or deleting.
- **Late penalties:** after the grace period, a % or fixed amount per day or month (setting `late_penalty`, copied into the plan at signing). Finance can waive part or all of a penalty with a reason.
- **Sold:** a contract whose installments are all paid moves the unit to *sold*.
- **Statements:** download the client statement as a PDF in Arabic or English from the contract page. `/collections` lists what is due and overdue.

Details: [docs/PLAN.md §13](docs/PLAN.md#13-decisions-made-while-building-phase-6).

## Brokers and commissions

- **Broker companies** (`/brokers`): each brokerage with its register number, agreement dates and agents. A suspended company, or one whose agreement has ended, can't bring new clients. To give an agent a portal login, create a user with the *Broker* role and pick the agent.
- **Crediting a lead:** a lead with source *Broker* names the company (and optionally the agent). The broker is fixed once a commission exists.
- **Broker portal** (`/portal`): brokers register clients, follow their stage, browse available units and see their commissions. A registered client is protected for `broker_protection_days` (90 by default). A client already known to Eshbelia is refused with the same neutral message, whoever the client belongs to. When another broker's protection has lapsed, the new broker takes the client over.
- **Commission rules** (`/commission-rules`): a rate on the net or list price, payable after a % of the price is collected, for every company, project or unit type, or for a particular one. The most specific rule valid on the contract date applies.
- **Commissions** (`/commissions`): created when a broker client's contract is signed, and eligible once enough is collected. Finance approves them, records the payout, or cancels them with a reason, and can adjust the rate before approval. If no rule matched, the rate starts at 0% for Finance to set.

Details: [docs/PLAN.md §14](docs/PLAN.md#14-decisions-made-while-building-phase-7).

## Cancellation, transfer and handover

- **Cancellation:** anyone selling can ask to cancel a signed contract, with a reason and a deduction (a % of what the client has paid, 10% by default per project). Payments pause until the Sales Director decides; they can change the deduction. Approval cancels the unpaid installments, frees the unit, marks the lead lost, and cancels the broker's commission, or flags it for clawback if it was already paid.
- **Refunds:** Finance pays the refund from the contract page, in one or several payments, by any method. Each is a negative receipt in the ledger. Reasons are kept in `/cancellation-reasons`, and every cancellation is listed in `/cancellations`.
- **Transfer (تنازل):** moves a signed contract to new buyers from a chosen date, with a transfer fee (% of the net price or fixed, per project). It needs the Sales Director's approval and, by default, no overdue installments. Remaining installments and the payment history stay with the contract; former buyers stay on the record and the statement. All transfers are in `/transfers`.
- **Handover:** records the day the keys were handed over; the unit becomes *delivered*, and the contract can no longer be cancelled.

Details: [docs/PLAN.md §15](docs/PLAN.md#15-decisions-made-while-building-phase-8).

## Notifications

- **Bell:** the top bar shows unread notifications for leads assigned to you, approvals waiting for you, deadlines coming up (visits, tasks, holds, reservations, installments) and money events (payments, bounced cheques, refunds, commissions). Opening one takes you to the lead or contract. Brokers get a bell in the portal for their commissions.
- **Who is told:** the person concerned (lead owner, assignee, requester) or everyone whose role can act on it, within their team where the role is team-scoped. You're never told about your own actions.
- **Email:** urgent kinds are also emailed, in the user's language. Each user chooses in-app and email per kind in `/notifications/settings`. Emails are sent by the worker every minute and retried for up to a day; in development they land in Mailpit (http://localhost:8025).

Details: [docs/PLAN.md §16](docs/PLAN.md#16-decisions-made-while-building-phase-9).

## Reports and dashboards

- **Home page:** open leads, new leads this month, visits in the next 7 days, contracts signed this month, money collected, overdue installments and available units. Each tile opens the page behind it.
- **Sales** (`/reports/sales`): new leads, conversion, contracts, contracted value and money collected for a period (the last 12 months unless you pick another), with a monthly chart, a funnel of how far leads got, leads by source, the sales team ranked by contracted value, and lost reasons. Filter by project, and by team if you see the whole company.
- **Inventory** (`/reports/inventory`): units available, held, sold and kept by land owners, per project and unit type, with the value still for sale.
- **Collections** (`/reports/collections`): due and paid this month and to date, the collection rate, what's overdue and for how long, cheques waiting to clear, and the contracts most behind.
- **Who sees what:** every staff role can open the reports, within its usual data scope (an agent sees their own leads and contracts; a manager sees their team's). Managers, the director, Finance and Admin can export.
- **Excel:** "Export to Excel" downloads the report with every figure on its own sheet. Sheets run right to left in Arabic, with frozen headers and filters, and they list every row (all overdue contracts, every contract signed, every available unit). Each export is recorded in the audit log.

Details: [docs/PLAN.md §17](docs/PLAN.md#17-decisions-made-while-building-phase-10).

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
- **Jobs**: Celery worker and beat run on Redis. Beat sends site-visit reminders every 5 minutes, expires holds and reservations every minute, sends deadline reminders every 5 minutes and pending notification emails every minute, and at 08:00 Cairo time reminds about installments due within a week. At 01:00 Cairo time it marks late installments overdue and recalculates late penalties (Finance can also run it from `/collections`).

## Data model

About 50 tables. The core of a sale, without columns (each domain has a detailed diagram in [docs/PLAN.md §2](docs/PLAN.md#2-erd)):

```mermaid
erDiagram
    TEAMS ||--o{ USERS : "members"
    PROJECTS ||--o{ PLOTS : ""
    PLOTS ||--o{ PLOT_PARTNERSHIPS : "land owners' shares"
    LAND_OWNERS ||--o{ PLOT_PARTNERSHIPS : ""
    PLOTS ||--o{ BUILDINGS : ""
    BUILDINGS ||--o{ FLOORS : ""
    FLOORS ||--o{ UNITS : ""
    PROJECTS ||--o{ PRICE_LISTS : "versioned"
    PRICE_LISTS ||--o{ PRICE_LIST_ITEMS : "price per unit"
    CONTACTS ||--o{ CONTACT_PHONES : ""
    PHONE_NUMBERS ||--o{ CONTACT_PHONES : "shared only if flagged"
    CONTACTS ||--o{ LEADS : ""
    USERS ||--o{ LEADS : "owns"
    BROKER_COMPANIES ||--o{ LEADS : "brought"
    LEADS ||--o{ LEAD_STAGE_HISTORY : ""
    LEADS ||--o{ SITE_VISITS : ""
    LEADS ||--o{ ACTIVITIES : "calls, notes, tasks"
    UNITS ||--o| UNIT_OCCUPANCY : "one live hold / reservation / contract"
    LEADS ||--o{ UNIT_HOLDS : ""
    LEADS ||--o{ RESERVATIONS : ""
    RESERVATIONS ||--o| CONTRACTS : "becomes"
    UNITS ||--o{ CONTRACTS : ""
    CONTRACTS ||--o{ CONTRACT_PARTIES : "buyers and shares"
    CONTRACTS ||--o| PAYMENT_PLANS : ""
    PAYMENT_PLANS ||--o{ INSTALLMENTS : ""
    CONTRACTS ||--o{ CONTRACT_CHARGES : "penalties, fees"
    CONTRACTS ||--o{ PAYMENTS : "receipts, refunds"
    PAYMENTS ||--o{ PAYMENT_ALLOCATIONS : "settle"
    INSTALLMENTS ||--o{ PAYMENT_ALLOCATIONS : ""
    CONTRACTS ||--o| COMMISSIONS : "broker deals"
    CONTRACTS ||--o{ CONTRACT_CANCELLATIONS : ""
    CONTRACTS ||--o{ CONTRACT_TRANSFERS : "tanazul"
    CONTRACTS ||--o{ APPROVAL_REQUESTS : "discount, cancel, transfer"
    USERS ||--o{ NOTIFICATIONS : ""
    USERS ||--o{ AUDIT_LOGS : "acted"
```

Every table has `created_at/updated_at`, `created_by/updated_by` and soft delete (`deleted_at`), and edits carry a `version` for optimistic locking. A unit's `status` is kept in step with `unit_occupancy` by a database trigger.

## API overview

213 endpoints under `/api/v1`, documented live at `/docs` (Swagger) and `/redoc`. Each row lists the main paths; every list takes `page`, `size`, `sort` and filters.

| Area | Paths | Who |
|---|---|---|
| Sign-in | `/auth/login`, `/auth/refresh` (rotating cookie), `/auth/logout`, `/auth/me`, `/auth/change-password` | everyone |
| People and settings | `/users`, `/teams`, `/settings`, `/projects/{id}/settings`, `/audit-logs` | admin (read: per permission) |
| Inventory | `/projects` (+ `/availability` grid), `/plots`, `/plot-partnerships`, `/buildings`, `/floors`, `/units` (+ owner share), `/land-owners`, `/price-lists` (generate, activate) | staff read; admin and director edit |
| Contacts and leads | `/contacts` (+ `phone-check`, `merge`, phones), `/phone-numbers/share`, `/leads` (+ `assign`, `assignees`) | sales roles, in their scope |
| Lead capture | `POST /public/leads` (API key + HMAC signature), `/api-clients` | websites and bots; admin manages keys |
| Pipeline | `/pipeline/board`, `PATCH /leads/{id}/stage`, `/lost-reasons`, `/site-visits`, `/activities`, `/leads/{id}/timeline` | sales roles |
| Selling | `/holds`, `/reservations`, `/contracts` (+ `sign`, `void`, `signed-document`), `/approvals`, `/documents`, `/leads/{id}/sales`, `/units/{id}/occupancy` | sales roles; approvals by limit |
| Money | `/payment-plans`, `/contracts/{id}/payment-plan`, `/contracts/{id}/payments`, `/contracts/{id}/statement(.pdf)`, `/payments` (+ `reverse`, `cheque`), `/charges/{id}/waive`, `/collections` | Finance records; others read in scope |
| Brokers | `/broker-companies`, `/broker-agents`, `/commission-rules`, `/commissions` (+ approve, pay, clawback), `/portal/*` | Finance and sales management; brokers use `/portal` |
| After the sale | `/contracts/{id}/cancellations`, `/cancellations` (+ approve, refunds), `/contracts/{id}/transfers`, `/transfers`, `/contracts/{id}/handover`, `/cancellation-reasons` | request: sales roles; approve: director |
| Notifications | `/notifications` (+ `summary`, `read`, `read-all`), `/notifications/preferences` | everyone, their own |
| Reports | `/reports/overview`, `/reports/{sales,inventory,collections}` and `.xlsx` | staff; export: managers, director, Finance, admin |
| Health | `/health` (database and Redis), `/health/live` | probes |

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

### Tests

- **Backend:** `cd backend && uv run pytest` runs the unit tests; with `INTEGRATION=1` and a test `DATABASE_URL` it also runs the integration tests (about 400 in all, 94% line coverage). CI also checks that migrations go up, down and up again and match the models.
- **End to end:** Playwright drives the real app in a browser: signing in (Arabic, right to left), an agent reserving a unit for a new lead, turning a reservation into a signed contract with installments, Finance recording a payment, a cancellation that waits for the sales director's approval, a transfer to a new buyer (تنازل), a fully paid unit being handed over, and the light/dark appearance setting. Each test builds its own sale through the API, so they don't depend on each other. Start the stack with demo data (`make up && make seed`), then `make e2e`, which reads the seed password from `.env`. The tests change data, so reseed afterwards. Locally you can use an installed browser with `PW_CHANNEL=msedge` or `chrome` instead of `npx playwright install chromium`.

Backend tooling uses [uv](https://docs.astral.sh/uv/): run `cd backend && uv sync` to set up, then `uv run pytest`. Integration tests need `INTEGRATION=1` and a `DATABASE_URL`; note that they rebuild that database's schema, so point them at a test database.

### Running the API without Docker on Windows

psycopg's async driver can't use Windows' default event loop, so start uvicorn with the selector loop:

```bash
cd backend
uv run uvicorn app.main:app --reload --loop asyncio:SelectorEventLoop
```

Scripts (`python -m scripts.seed`, `python -m scripts.create_admin`) and the test suite select that loop themselves.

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
- Lists take `page`, `size` (up to 100) and `sort` (`field`, or `-field` for descending), and return `{items, total, page, size, pages}`. Search with `q` ignores Arabic diacritics and letter variants (أ/إ/آ → ا, ة → ه, ى → ي).
- Updates are `PATCH` with the `version` you read; a stale version returns 409 `VERSION_CONFLICT`.
- Sign-in is limited per IP and per email, and all requests are limited per IP (signed out) or per user (signed in). Limits are skipped if Redis is down.

## Deploying

Put a TLS-terminating reverse proxy (Caddy, nginx, a cloud load balancer) in front of the `web` service, and make sure it **replaces** any incoming `X-Forwarded-For` header. The Next.js `/api` proxy passes that header on, and the API uses it for rate limiting and audit IPs. Set a long random `SECRET_KEY` (the API refuses to start in production with a default or short one), and set `APP_ENV=production` so cookies are marked `Secure`.
