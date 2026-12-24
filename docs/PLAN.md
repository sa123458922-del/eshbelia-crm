# Eshbelia Real Estate CRM: Schema & Structure Proposal

Status: **approved (v2, 2026-12-22)**, with the seven changes listed in §7 folded into the sections below.
Progress: Phase 0 (scaffold) and Phase 1 (platform core) are done. §8 records what Phase 1 settled that this plan left open.

---

## 1. Conventions that apply to every table

| Concern | Decision |
|---|---|
| Primary keys | `uuid` (`gen_random_uuid()`, built into PostgreSQL 13+, so no `pgcrypto`). Avoids guessable IDs in the broker portal and public lead API. `audit_logs` uses `bigint identity` for write speed. |
| Extensions | Only `pg_trgm` (fuzzy search) and `btree_gist` (exclusion constraints). No `citext`: emails are stored lower-case, enforced by a `CHECK`, with a partial unique index. |
| Common columns (`AuditMixin`) | `created_at`, `updated_at` (timestamptz, stored UTC, shown in Africa/Cairo), `created_by_id`, `updated_by_id` (FK users), `deleted_at`, `deleted_by_id` (soft delete), `version int` (optimistic locking). |
| Soft delete | Default query filter hides `deleted_at IS NOT NULL`. Every business unique constraint is a **partial unique index** `WHERE deleted_at IS NULL`. |
| Money | `numeric(14,2)`, currency fixed to EGP (stored in `system_settings`, not per row). |
| Area | `numeric(10,2)` m². |
| Enums | Postgres native enums created by Alembic; mirrored as Python `StrEnum`. |
| Bilingual names | `name_ar` (required) + `name_en` (optional) on lookups and master data. |
| Human numbers | Contract `ESH-C-2026-000123`, reservation `ESH-R-…`, receipts via a `number_sequences` table locked per (kind, year). |
| Search | `search_vector tsvector` (generated column) on contacts, leads, units, projects; built from Arabic‑normalised text (see §4) + `pg_trgm` GIN index for partial/fuzzy names and phone suffix search. |

---

## 2. ERD

The model has about 40 tables, so it is split into six domain diagrams. Lines that cross domains are noted in each diagram.

### 2.1 Identity, access, teams

```mermaid
erDiagram
    users {
        uuid id PK
        string email UK "lower-case, CHECK enforced"
        string phone_e164
        string full_name_ar
        string full_name_en
        string password_hash
        enum role "admin|sales_director|sales_manager|sales_agent|broker|finance|viewer"
        uuid team_id FK
        uuid broker_agent_id FK "only for role=broker"
        bool accepts_leads "in round-robin pool"
        string locale "ar|en"
        bool is_active
        timestamptz last_login_at
    }
    teams {
        uuid id PK
        string name_ar
        string name_en
        uuid manager_id FK
        uuid director_id FK
    }
    team_assignment_cursors {
        uuid team_id PK,FK
        uuid last_assigned_user_id FK
        timestamptz updated_at
    }
    refresh_tokens {
        uuid id PK
        uuid user_id FK
        uuid family_id "rotation + reuse detection"
        string token_hash UK
        timestamptz expires_at
        timestamptz revoked_at
        string ip
        string user_agent
    }
    api_clients {
        uuid id PK
        string name "website, whatsapp-bot"
        string key_prefix UK
        string key_hash
        string hmac_secret_enc
        string[] scopes
        timestamptz last_used_at
        timestamptz revoked_at
    }
    teams ||--o{ users : "has members"
    users ||--o| teams : "manages"
    teams ||--|| team_assignment_cursors : "round-robin state"
    users ||--o{ refresh_tokens : ""
```

RBAC: the seven roles are fixed by the spec, so the role is an enum on `users` and the **permission matrix lives in code** (`core/permissions.py`, e.g. `units:reserve`, `payments:record`), fully unit-tested. Data scope is applied in repositories: an agent sees own leads, a manager sees the team, the director and admin see everything, and a broker sees only leads from their own company.

### 2.2 Projects & inventory

```mermaid
erDiagram
    projects {
        uuid id PK
        string code UK
        string name_ar
        string name_en
        string city "e.g. Sadat City"
        string district
        string address
        enum status "planning|under_construction|delivering|delivered"
        date launch_date
        date expected_delivery_date
        numeric lat
        numeric lng
    }
    land_owners {
        uuid id PK
        string full_name_ar
        string phone_e164
        string national_id_enc "encrypted at rest"
        string notes
    }
    plots {
        uuid id PK
        uuid project_id FK
        string code
        string plot_number
        numeric area_m2
        enum ownership "owned|partnership"
    }
    plot_partnerships {
        uuid id PK
        uuid plot_id FK
        uuid land_owner_id FK
        numeric owner_share_pct "of built area/units"
        date agreement_date
        uuid agreement_document_id FK
    }
    buildings {
        uuid id PK
        uuid plot_id FK
        uuid project_id FK "denormalised"
        string code
        string name_ar
        int floors_above
        int floors_below
        enum status "planned|excavation|structure|finishing|delivered"
        date delivery_date
    }
    floors {
        uuid id PK
        uuid building_id FK
        int level "-1 basement, 0 ground, n, roof = top+1"
        string label_ar
    }
    units {
        uuid id PK
        uuid project_id FK "denormalised for filters"
        uuid building_id FK
        uuid floor_id FK "entry floor"
        string code "UK per project"
        enum unit_type "apartment|duplex|penthouse|roof|commercial"
        smallint floors_span "2 for duplex"
        numeric area_m2 "gross"
        numeric net_area_m2
        numeric outdoor_area_m2 "garden or roof"
        smallint bedrooms
        smallint bathrooms
        enum view "street|garden|corner|back|main_road|other"
        enum finishing "core_shell|semi_finished|fully_finished|super_lux"
        numeric price_per_m2 "cached from active price list"
        numeric total_price "cached from active price list"
        enum status "available|on_hold|reserved|contracted|sold|delivered|owner_share (trigger-managed, see 2.4)"
        uuid land_owner_id FK "set only if owner_share"
        timestamptz handed_over_at
    }
    price_lists {
        uuid id PK
        uuid project_id FK
        int version "UK with project"
        string name
        date effective_from
        date effective_to
        enum status "draft|active|archived"
        uuid approved_by_id FK
        timestamptz approved_at
    }
    price_list_items {
        uuid id PK
        uuid price_list_id FK
        uuid unit_id FK
        numeric price_per_m2
        numeric total_price
    }
    projects ||--o{ plots : ""
    plots ||--o{ plot_partnerships : ""
    land_owners ||--o{ plot_partnerships : ""
    plots ||--o{ buildings : ""
    buildings ||--o{ floors : ""
    floors ||--o{ units : ""
    buildings ||--o{ units : ""
    land_owners ||--o{ units : "owner share"
    projects ||--o{ price_lists : ""
    price_lists ||--o{ price_list_items : ""
    units ||--o{ price_list_items : ""
```

Key constraints:
- `CHECK ((status = 'owner_share') = (land_owner_id IS NOT NULL))`: an owner-share unit can never carry a sales status, and a sales unit can never have an owner.
- `UNIQUE (project_id, code) WHERE deleted_at IS NULL` on units, and `UNIQUE (building_id, level)` on floors.
- Price lists: `EXCLUDE USING gist (project_id WITH =, daterange(effective_from, effective_to) WITH &&) WHERE status = 'active'` (btree_gist). Two active lists can never overlap.
- Pricing workflow: draft a list → "generate from rules" (base price/m² + premiums for floor, view, type) produces per-unit items that can be edited one by one → activate, which refreshes the cached unit prices. Reservations and contracts **snapshot** the price and `price_list_id`, so later list changes never alter a signed deal.

### 2.3 Contacts, leads, pipeline

```mermaid
erDiagram
    contacts {
        uuid id PK
        string full_name_ar
        string full_name_en
        string email
        string national_id_enc
        string nationality "ISO 3166-1 alpha-2, default EG"
        string city
        string occupation
        enum preferred_language
        uuid merged_into_id FK "set when merged away (row is soft-deleted)"
    }
    phone_numbers {
        string phone_e164 PK
        bool is_shared "explicit 'shared number' flag"
        uuid shared_marked_by_id FK
        string shared_reason
    }
    contact_phones {
        uuid id PK
        uuid contact_id FK
        string phone_e164 FK "composite FK (phone_e164, is_shared)"
        bool is_shared "copied from phone_numbers via ON UPDATE CASCADE"
        string raw_input
        enum kind "mobile|whatsapp|landline"
        bool is_primary
    }
    contact_merges {
        uuid id PK
        uuid source_contact_id FK "merged away"
        uuid target_contact_id FK "survivor"
        jsonb source_snapshot
        jsonb moved_counts "leads, activities, payments..."
        uuid merged_by_id FK
        timestamptz merged_at
    }
    leads {
        uuid id PK
        uuid contact_id FK
        enum source "website|whatsapp|facebook_ads|instagram_ads|walk_in|phone_call|broker|referral|event"
        jsonb source_meta "utm, campaign, ad_id, event name"
        string external_ref "idempotency, UK with source"
        uuid broker_agent_id FK
        uuid referred_by_contact_id FK
        uuid team_id FK
        uuid assigned_to_id FK
        enum stage "new|contacted|qualified|site_visit|negotiation|reservation|contract|won|lost"
        timestamptz stage_changed_at
        timestamptz last_activity_at "last real contact"
        uuid interest_project_id FK
        enum[] interest_unit_types
        smallint bedrooms_min
        numeric budget_min
        numeric budget_max
        enum payment_method "cash|installments|either"
        smallint score "0-100"
        jsonb score_breakdown
        enum temperature "hot|warm|cold"
        uuid lost_reason_id FK
        string lost_notes
        date expected_close_date
        timestamptz won_at
        uuid unit_id FK "unit being negotiated"
    }
    lead_stage_history {
        uuid id PK
        uuid lead_id FK
        enum from_stage
        enum to_stage
        uuid changed_by_id FK
        timestamptz changed_at
        int seconds_in_prev_stage
        uuid lost_reason_id FK
        string note
        bool is_system "moved by an event, not a person"
    }
    lost_reasons {
        uuid id PK
        string code
        string name_ar
        string name_en
        bool is_active
        bool is_system
        int sort_order
    }
    site_visits {
        uuid id PK
        uuid lead_id FK
        uuid project_id FK
        uuid agent_id FK
        timestamptz scheduled_at
        smallint duration_min
        enum status "scheduled|completed|no_show|cancelled"
        string notes
        string outcome_notes
        string cancel_reason
        timestamptz closed_at
        int reschedule_count
        timestamptz reminder_24h_sent_at
        timestamptz reminder_1h_sent_at
    }
    contacts ||--o{ contact_phones : ""
    phone_numbers ||--o{ contact_phones : "1 row unless is_shared"
    contacts ||--o{ contact_merges : ""
    contacts ||--o{ leads : "many inquiries over time"
    leads ||--o{ lead_stage_history : ""
    lost_reasons ||--o{ leads : ""
    leads ||--o{ site_visits : ""
```

- **Phone normalisation:** every phone goes through `normalize_eg_phone()`, which converts Arabic‑Indic digits ٠-٩ to 0-9, strips spaces and dashes, and maps `01x…`, `201x…` and `00201x…` to `+201x…`, validated with `phonenumbers`.
- **Duplicates are a soft stop, not a hard failure.** Creating a contact whose phone already exists returns `409 CONTACT_PHONE_EXISTS` with the matching contact or contacts, limited to what the caller is allowed to see. The UI then offers three choices:
  1. **Attach:** open a new lead on the existing contact, which is the default.
  2. **Merge:** move phones, leads, activities, documents, reservations, contracts and payments into the surviving contact. The other contact is soft-deleted with `merged_into_id` set, a row is written to `contact_merges`, and the whole merge is audited. It needs the `contacts:merge` permission (Sales Manager and above).
  3. **Mark as shared number,** for example a family landline or an office switchboard. This needs `contacts:share_phone` and a reason.
- **How the database enforces this, with no triggers:** `phone_numbers` holds one row per number with its `is_shared` flag. `contact_phones` copies the flag through a composite FK `(phone_e164, is_shared) → phone_numbers(phone_e164, is_shared) ON UPDATE CASCADE`. A partial unique index `contact_phones(phone_e164) WHERE NOT is_shared AND deleted_at IS NULL` then allows exactly one contact per number unless it is flagged shared. Clearing the flag fails while more than one contact still uses the number.
- **Public capture API and WhatsApp bot:** there is no UI there, so a match is auto-attached. If the number is shared and matches several contacts, a new contact is created and flagged for review. If an open lead for the same project exists, the system logs a "re-inquiry" activity on it, raises the score and notifies the owner.
- **Broker submissions** that match an existing contact get a neutral "already registered" response that does not reveal the contact (90-day protection, §2.6).
- **Round-robin:** `SELECT … FROM team_assignment_cursors WHERE team_id = :t FOR UPDATE`, then pick the next active `accepts_leads` user by stable order. This is safe under concurrent captures.
- **Won/Lost:** `CHECK (stage <> 'lost' OR lost_reason_id IS NOT NULL)`.
- **System-managed stages:** `reservation`, `contract` and `won` are set only by sales services, never by a manual stage change:

  | Sales event | Lead stage |
  |---|---|
  | Reservation created | `reservation` |
  | Contract created (draft or pending approval) | `contract` |
  | Contract signed | `won` |
  | Reservation cancelled or expired | back to `negotiation` |
  | Contract cancelled | `lost`, with the system reason "contract cancelled" |

  The manual stage API (`PATCH /leads/{id}/stage`) rejects these stages as a target *or* a source with `422 STAGE_SYSTEM_MANAGED`. The Kanban renders those columns as drop-disabled: there is no drop target, they are visually locked, and a tooltip explains why. Cards in them cannot be dragged out. A lead in those stages can still be marked `lost` only by cancelling the underlying reservation or contract.
- `lost_reasons.is_system` marks reasons the system itself sets (such as "contract cancelled"). Users cannot pick them by hand.

### 2.4 Holds, reservations, contracts, approvals, cancellation, transfer

```mermaid
erDiagram
    unit_occupancy {
        uuid unit_id PK,FK "PK = at most one occupant per unit"
        enum stage "on_hold|reserved|contracted|sold|delivered (mirrors units.status)"
        uuid lead_id FK
        uuid contact_id FK "current buyer; changes on transfer"
        uuid hold_id FK
        uuid reservation_id FK
        uuid contract_id FK
        timestamptz since
    }
    unit_holds {
        uuid id PK
        uuid unit_id FK
        uuid lead_id FK
        uuid held_by_id FK
        timestamptz expires_at
        enum status "active|released|expired|converted"
        string release_reason
    }
    reservations {
        uuid id PK
        string reservation_number UK
        uuid unit_id FK
        uuid lead_id FK
        uuid contact_id FK
        uuid hold_id FK
        uuid price_list_id FK "snapshot"
        numeric unit_price_snapshot
        numeric deposit_amount
        string receipt_number UK
        uuid deposit_payment_id FK
        timestamptz reserved_at
        timestamptz expires_at "deadline to sign contract"
        enum status "active|converted|cancelled|expired"
        string cancel_reason
    }
    contracts {
        uuid id PK
        string contract_number UK
        uuid unit_id FK
        uuid contact_id FK "current primary buyer"
        uuid lead_id FK
        uuid reservation_id FK "composite FK (reservation_id, unit_id)"
        date contract_date
        numeric list_price
        numeric discount_amount
        numeric discount_pct "generated: discount / list price"
        numeric net_price
        numeric maintenance_deposit
        enum status "draft|pending_approval|signed|cancellation_pending|cancelled"
        uuid discount_approval_id FK
        timestamptz signed_at
        timestamptz fully_paid_at "set by finance; unit becomes sold"
        timestamptz handed_over_at "unit becomes delivered"
        uuid handover_document_id FK
        uuid signed_document_id FK
        date delivery_date
    }
    contract_parties {
        uuid id PK
        uuid contract_id FK
        uuid contact_id FK
        numeric share_pct "joint buyers"
        date valid_from
        date valid_to "null = current owner"
        uuid transfer_id FK
    }
    approval_requests {
        uuid id PK
        enum kind "contract_discount|contract_cancellation|contract_transfer"
        uuid contract_id FK
        uuid cancellation_id FK
        uuid transfer_id FK
        jsonb payload
        numeric required_discount_pct "the approver's limit must reach it"
        enum status "pending|approved|rejected|withdrawn"
        uuid requested_by_id FK
        timestamptz requested_at
        string request_notes
        uuid decided_by_id FK
        timestamptz decided_at
        string decision_notes
    }
    cancellation_reasons {
        uuid id PK
        string name_ar
        string name_en
        bool is_active
    }
    contract_cancellations {
        uuid id PK
        uuid contract_id FK "one non-rejected per contract"
        uuid reason_id FK
        string reason_notes
        numeric total_paid_snapshot
        numeric penalty_pct
        numeric penalty_amount
        numeric refund_amount "total_paid - penalty"
        numeric refunded_amount "sum of refund payments"
        enum status "pending_approval|approved|rejected|refunded"
        uuid approval_request_id FK
        timestamptz effective_at
    }
    contract_transfers {
        uuid id PK
        string transfer_number UK
        uuid contract_id FK
        jsonb from_parties_snapshot
        jsonb to_parties
        numeric transfer_fee
        uuid transfer_fee_charge_id FK
        numeric remaining_balance_snapshot
        enum status "pending_approval|approved|completed|rejected"
        uuid approval_request_id FK
        date effective_date
        uuid document_id FK "signed tanazul"
    }
    documents {
        uuid id PK
        enum kind "contract_pdf|receipt|national_id|agreement|transfer|cancellation|handover|other"
        string storage_key
        string filename
        string mime_type
        bigint size_bytes
        string sha256
        uuid contact_id FK
        uuid contract_id FK
        uuid reservation_id FK
        uuid unit_id FK
        uuid plot_id FK "exactly one owner (CHECK num_nonnulls = 1)"
        string title
    }
    unit_holds ||--o| reservations : "converts to"
    reservations ||--o| contracts : "converts to"
    contracts ||--o{ contract_parties : "ownership history"
    contracts ||--o{ approval_requests : ""
    contracts ||--o{ contract_cancellations : ""
    cancellation_reasons ||--o{ contract_cancellations : ""
    contracts ||--o{ contract_transfers : ""
    contract_transfers ||--o{ contract_parties : "starts / ends"
    contracts ||--o{ documents : ""
```

#### Unit status is owned by the database (change 6)

`unit_occupancy.stage` is the single source of truth for a unit's sales status, and `units.status` follows it in the same statement and transaction:

- **`trg_occupancy_sync_unit`** runs `AFTER INSERT OR UPDATE OR DELETE ON unit_occupancy`. It sets `units.status` to `NEW.stage`. On delete it sets `available`, or `owner_share` if the unit has a land owner.
- **`trg_units_status_guard`** runs `BEFORE UPDATE OF status, land_owner_id ON units`. It recomputes the expected status from occupancy and `land_owner_id` and raises `unit_status_inconsistent` if a write disagrees. No ORM call, raw SQL or admin script can desync the two.
- **`trg_occupancy_owner_share_guard`** runs `BEFORE INSERT ON unit_occupancy` and refuses to occupy a unit that is an owner share.
- A **migration test** asserts that a direct `UPDATE units SET status='sold'` fails.

| Event | `unit_occupancy` | `units.status` |
|---|---|---|
| Hold | insert `on_hold` | `on_hold` |
| Reservation | insert or update `reserved` | `reserved` |
| Contract draft / pending approval | stays `reserved`, `contract_id` set | `reserved` |
| Contract signed | `contracted` | `contracted` |
| Contract fully paid (same transaction as the final allocation) | `sold` | `sold` |
| Handover | `delivered` | `delivered` |
| Hold released or expired, reservation cancelled or expired, contract cancelled | delete | `available` |

- **"Sold" means fully paid.** `delivered` takes precedence: a unit handed over before its last installment shows `delivered`, and whether it is fully paid is read from `contracts.fully_paid_at`.
- **Reverting a payment:** if a reversal makes a sold contract no longer fully paid, the stage goes back to `contracted` in the same transaction.
- **Inventory reports** count `contracted + sold + delivered` as "sold inventory".

#### Four layers against double booking

1. **Row lock:** `SELECT … FROM units WHERE id = :id FOR UPDATE NOWAIT` at the start of every hold, reserve, contract, cancel or transfer operation.
2. **`unit_occupancy` with `unit_id` as PK:** at most one active holder per unit across holds, reservations and contracts.
3. **Partial unique indexes:**
   - `unit_holds(unit_id) WHERE status='active'`
   - `reservations(unit_id) WHERE status='active'`
   - `contracts(unit_id) WHERE status <> 'cancelled' AND deleted_at IS NULL`
4. **Composite FK** `contracts(reservation_id, unit_id) → reservations(id, unit_id)`.

A concurrency test fires N parallel reservations at one unit and requires exactly one to succeed. Auto-release runs as a Celery beat task every minute using `FOR UPDATE SKIP LOCKED`. The hold duration comes from `system_settings`, with a per-project override.

#### Discount approval (change 4)

- **Limits:** `system_settings.discount_limits` defaults to `{"sales_agent": 2, "sales_manager": 5, "sales_director": 10, "admin": 100}`, in % of list price.
- **Over the limit:** if a contract's `discount_pct` exceeds the creator's limit, its status becomes `pending_approval`. An `approval_requests` row (`contract_discount`) records the requested %.
- **Who can approve:** a user whose role limit is at least the requested %. Requesters can never approve their own request.
- **After approval:** the contract returns to `draft`, ready to sign.
- **After rejection:** the contract stays unsignable until its discount is reduced.
- **Editing after approval:** changing the list price, discount or plan of an approved contract voids the approval and re-evaluates it.
- **Enforcement:** the service refuses `sign` unless `discount_pct <= signer's limit` or there is an approved request for exactly that %. This is covered by tests.
- **The unit stays held:** it remains `reserved` the whole time, so nobody can take it while approval is pending.

#### Contract cancellation (change 1). Sales Director approval

1. **Request (agent or manager).** The request gives a reason (`cancellation_reasons`) and notes. The system snapshots `total_paid` (posted receipts on the contract minus reversals) and proposes:
   - `penalty_pct` from `system_settings.cancellation_penalty_pct`, with a per-project override
   - `penalty_amount`
   - `refund_amount = total_paid − penalty_amount`

   The contract becomes `cancellation_pending`. While it is pending, new receipts are blocked and the unit stays occupied.
2. **Approval.** A Sales Director or Admin (`contracts:approve_cancellation`) may adjust the penalty % or refund before approving. Rejecting returns the contract to `signed`.
3. **On approval, in one transaction:**
   - The contract becomes `cancelled`.
   - Unpaid installments and open charges become `cancelled`.
   - Commissions that are `pending`, `eligible` or `approved` become `cancelled`. Commissions already `paid` become `clawback_due`, and Finance is notified.
   - The occupancy row is deleted, so the trigger sets the unit to `available`.
   - The lead becomes `lost` with the system reason "contract cancelled".
4. **Refunds.** Finance records refund payments (`kind = refund`, negative amount, `cancellation_id` set). A refund can be split, for example across several cheques. When `refunded_amount = refund_amount` the cancellation becomes `refunded`.
5. **Unsigned drafts** with no payments allocated can be voided by a Sales Manager without this flow. Their reservation goes back to `active`.

Every step is audited and notifies the requester, Finance and, if a broker is involved, the broker company (status only).

#### Unit transfer, تنازل (change 2)

1. **Request.** The request names the new buyer(s) with shares, the transfer fee and the effective date, and attaches the signed تنازل document. The fee defaults from `system_settings.transfer_fee` (% of net price or a fixed amount, with a per-project override). Preconditions:
   - the contract is `signed`
   - no cancellation is pending
   - no overdue installments, configurable with `transfer_requires_no_arrears`, default `true`
2. **Approval** by a Sales Director or Admin. This is a default, since the spec didn't name an approver for transfers.
3. **On completion, in one transaction:**
   - Current `contract_parties` get `valid_to = effective_date`, and the new parties are inserted with `valid_from = effective_date`.
   - `contracts.contact_id` and `unit_occupancy.contact_id` move to the new primary buyer.
   - The transfer fee becomes a `contract_charges` row (`transfer_fee`), due on the effective date.
   - The remaining installments, payment plan, contract number, broker commission and unit status are unchanged. The new buyer now owes them.
4. **History is kept in full.** Payments keep their original payer. The client statement shows ownership periods, with payments before the effective date attributed to the previous buyer. Both contacts' timelines show the transfer, and the previous buyer keeps a read-only link to the contract.

### 2.5 Payment plans, installments, charges, payments

```mermaid
erDiagram
    payment_plan_templates {
        uuid id PK
        uuid project_id FK "null = global"
        string name_ar
        enum plan_type "cash|installments|custom"
        numeric down_payment_pct
        smallint installments_count
        enum frequency "monthly|quarterly|semi_annual|annual"
        smallint first_due_offset_months
        numeric maintenance_deposit_pct
        smallint maintenance_due_offset_months
        bool is_active
    }
    payment_plan_template_items {
        uuid id PK
        uuid template_id FK
        smallint seq
        enum kind "down_payment|installment|delivery|maintenance|other"
        numeric pct
        smallint offset_months
        string label_ar
    }
    payment_plans {
        uuid id PK
        uuid contract_id FK,UK
        uuid template_id FK
        jsonb template_snapshot
        jsonb penalty_policy "snapshot at signing"
        numeric total_amount
        date start_date
    }
    installments {
        uuid id PK
        uuid payment_plan_id FK
        uuid contract_id FK "denormalised"
        smallint seq "UK with plan"
        enum kind "down_payment|installment|delivery|maintenance|other"
        date due_date
        numeric amount
        numeric paid_amount "CHECK 0 <= paid <= amount"
        enum status "pending|partially_paid|paid|overdue|waived|cancelled"
        timestamptz paid_at
    }
    contract_charges {
        uuid id PK
        uuid contract_id FK
        enum kind "late_penalty|transfer_fee|admin_fee|other"
        uuid installment_id FK "late_penalty: UK per installment"
        uuid transfer_id FK
        date due_date
        numeric amount "penalty: recomputed by job"
        date accrued_through
        numeric paid_amount
        numeric waived_amount
        enum status "open|paid|waived|cancelled"
        uuid waived_by_id FK
        timestamptz waived_at
        string waive_reason
    }
    payments {
        uuid id PK
        string receipt_number UK
        enum kind "receipt|refund|reversal"
        uuid contact_id FK "payer / payee"
        uuid contract_id FK
        uuid reservation_id FK "deposit before contract"
        uuid cancellation_id FK "refunds"
        numeric amount "signed: receipt > 0, refund < 0"
        date paid_on
        enum method "cash|bank_transfer|cheque|card|instapay"
        string bank_reference
        string cheque_number
        string cheque_bank
        date cheque_due_date
        enum cheque_status "pending|cleared|bounced"
        uuid recorded_by_id FK
        uuid reversal_of_id FK "UK: reversed once"
    }
    payment_allocations {
        uuid id PK
        uuid payment_id FK
        uuid installment_id FK
        uuid charge_id FK "exactly one of installment / charge"
        numeric amount
    }
    payment_plan_templates ||--o{ payment_plan_template_items : ""
    payment_plan_templates ||--o{ payment_plans : ""
    payment_plans ||--o{ installments : ""
    installments ||--o| contract_charges : "late penalty"
    payments ||--o{ payment_allocations : ""
    installments ||--o{ payment_allocations : ""
    contract_charges ||--o{ payment_allocations : ""
```

- **Schedule generator:** a pure function (`template + net_price + start_date → installments`) with heavy unit tests. Rounding remainders go to the last installment, so the sum always equals `net_price` exactly.
- **Signed money ledger:**
  - The sign of `amount` is enforced by `CHECK ((kind='receipt' AND amount>0) OR (kind='refund' AND amount<0) OR kind='reversal')`.
  - A reversal carries the opposite sign of its original. The original is never edited or deleted.
  - Collected cash is `SUM(amount)`.
- **Allocations:**
  - One payment can be split across installments and charges.
  - `CHECK (num_nonnulls(installment_id, charge_id) = 1)` makes each allocation target exactly one of them.
  - The default order is the oldest installment first, then its penalty (`system_settings.allocation_order`, which can be switched to penalties first).
  - Finance can allocate manually.
- **The reservation deposit** is a receipt tied to the reservation. It is allocated to the down payment when the contract is signed.
- **Post-dated cheques** allocate only once `cheque_status = cleared` (configurable).

#### Late payment penalties (change 3)

- **Policy:** `system_settings.late_penalty`, with a per-project override. Example: `{"mode": "pct", "rate": 1.5, "period": "month", "grace_days": 15, "cap_pct_of_installment": 10}`.
  - `mode` is `pct` (% of the outstanding amount) or `fixed` (EGP).
  - `period` is `day` or `month`.
- **Snapshot:** the policy is copied into `payment_plans.penalty_policy` when the contract is signed, so changing the policy later never alters existing contracts.
- **Daily overdue job:**
  1. It marks installments `overdue` when they are past `due_date + grace_days` with an outstanding balance.
  2. For each such installment it **recomputes**, rather than adds to, the single `late_penalty` charge from the outstanding-balance history. That history is built from allocation dates, and accrual starts after the grace period.
  3. The amount is capped by `cap_pct_of_installment`.

  Because the charge is a pure function of dates and payments, the job is idempotent: rerunning it or back-dating a payment never double-charges. Accrual stops on the date the installment is fully paid.
- **Waiver:** Finance (`charges:waive`) can waive all or part of a penalty, with a required reason. It sets `waived_amount`, `waived_by_id`, `waived_at` and `waive_reason`, and is audited. The outstanding penalty is `amount − paid_amount − waived_amount`, and recomputation never undoes a waiver.

### 2.6 Brokers, activities, notifications, audit, settings

```mermaid
erDiagram
    broker_companies {
        uuid id PK
        string name_ar
        string commercial_register_no
        string tax_card_no
        string phone_e164
        enum status "active|suspended"
        date agreement_start
        date agreement_end
    }
    broker_agents {
        uuid id PK
        uuid broker_company_id FK
        string full_name_ar
        string phone_e164
        string email
        bool is_active
    }
    commission_rules {
        uuid id PK
        uuid project_id FK
        uuid broker_company_id FK "null = default for project"
        enum unit_type "null = all"
        numeric rate_pct
        enum basis "net_price|list_price"
        numeric eligible_after_collected_pct "e.g. 10 = after 10% collected"
        date effective_from
        date effective_to
    }
    commissions {
        uuid id PK
        uuid contract_id FK
        uuid broker_company_id FK
        uuid broker_agent_id FK
        uuid commission_rule_id FK
        numeric base_amount
        numeric rate_pct "snapshot"
        numeric amount
        enum status "pending|eligible|approved|paid|cancelled|clawback_due|clawed_back"
        timestamptz eligible_at
        timestamptz paid_at
        string payment_reference
    }
    activities {
        uuid id PK
        enum type "call|whatsapp|meeting|note|task|email|inquiry"
        enum direction "inbound|outbound"
        string subject
        text body
        enum call_outcome "answered|no_answer|busy|switched_off|wrong_number"
        int duration_sec
        timestamptz occurred_at
        uuid contact_id FK
        uuid lead_id FK
        uuid unit_id FK
        uuid assigned_to_id FK
        timestamptz due_at "tasks"
        timestamptz completed_at
        uuid completed_by_id FK
        enum priority "low|normal|high"
        jsonb meta "inquiry source, UTM"
    }
    notifications {
        uuid id PK
        uuid user_id FK
        string type "lead.assigned, hold.expiring, ..."
        jsonb params "rendered per locale in UI/email"
        string entity_type
        uuid entity_id
        timestamptz read_at
        timestamptz emailed_at
    }
    notification_preferences {
        uuid user_id PK,FK
        string type PK
        bool in_app
        bool email
    }
    audit_logs {
        bigint id PK
        timestamptz occurred_at
        uuid actor_user_id FK
        enum actor_role
        enum action "create|update|soft_delete|restore|delete|state_change|login|login_failed|logout|export"
        string entity_type
        uuid entity_id
        jsonb before
        jsonb after
        jsonb changed_fields
        string request_id
        inet ip
    }
    system_settings {
        string key PK
        jsonb value
    }
    broker_companies ||--o{ broker_agents : ""
    broker_companies ||--o{ commission_rules : ""
    broker_companies ||--o{ commissions : ""
```

- **Activities** use explicit nullable FKs (`contact_id`, `lead_id`, `unit_id`) with `CHECK (num_nonnulls(contact_id, lead_id, unit_id) >= 1)` instead of a polymorphic `entity_type`/`entity_id`, which keeps referential integrity.
- **Timeline** per client or unit is a service-level UNION of activities, stage history, site visits, holds, reservations, contracts, payments and audit entries, sorted by time and paginated. No duplicate storage.
- **Broker portal:** a broker user's queries are always filtered by `leads.broker_agent_id → broker_company_id`. Broker lead protection: if a broker submits a phone that already belongs to an open lead, the submission is rejected with a neutral message that does not leak the existing owner. The protection window defaults to 90 days, configurable.
- **Audit** is written automatically from a SQLAlchemy `before_flush` hook that captures attribute history on every model, so nothing depends on developers remembering to log. Sensitive fields (`password_hash`, `*_enc`) are masked. The table is append-only: a trigger rejects every `UPDATE` and `DELETE` (built in Phase 1; Phase 11 also removes those grants from the app's DB role). Monthly partitioning is ready if volume grows. Approval decisions, cancellations, transfers, merges and penalty waivers each write an extra `state_change` entry that carries the business reason.
- **Commissions on cancellation:** commissions that are `pending`, `eligible` or `approved` become `cancelled` automatically. Commissions already `paid` become `clawback_due`. Finance then deducts the amount from the broker's next payout or records a clawback, which moves the status to `clawed_back`.
- **Main `system_settings` keys**, with per-project overrides in `project_settings (project_id, key, value)` where noted (\*):
  - `hold_duration_minutes`\*
  - `reservation_validity_days`\*
  - `discount_limits`
  - `cancellation_penalty_pct`\*
  - `transfer_fee`\*
  - `transfer_requires_no_arrears`
  - `late_penalty`\*
  - `allocation_order`
  - `overdue_grace_days`
  - `broker_protection_days`
  - `lead_scoring_weights`
  - `cheque_allocate_on`

---

## 3. Folder structure

The backend uses vertical modules, each with the same clean-architecture layers (router → service → repository → models/schemas).

```
eshbelia-crm/
├── docker-compose.yml          # api, web, db, redis, worker, beat (+ mailpit in dev profile)
├── .env.example
├── Makefile                    # up, down, migrate, seed, test, lint, typecheck, e2e, openapi
├── README.md
├── docs/
│   ├── PLAN.md                 # this file
│   ├── architecture.md         # Mermaid architecture diagram
│   ├── erd.md
│   ├── api.md
│   └── adr/                    # short architecture decision records
├── .github/workflows/ci.yml    # ruff, mypy, pytest+coverage, eslint, tsc, playwright
│
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml          # uv; ruff, mypy --strict, pytest, coverage
│   ├── alembic.ini
│   ├── alembic/versions/
│   ├── app/
│   │   ├── main.py             # app factory, middleware, routers, /health
│   │   ├── api/v1.py           # mounts module routers
│   │   ├── core/
│   │   │   ├── config.py       # pydantic-settings
│   │   │   ├── security.py     # JWT, password hashing (argon2)
│   │   │   ├── permissions.py  # role → permission matrix, require() dependency
│   │   │   ├── errors.py       # AppError hierarchy + RFC 7807 problem+json handlers
│   │   │   ├── logging.py      # structlog JSON, request_id
│   │   │   ├── rate_limit.py   # Redis token bucket
│   │   │   ├── pagination.py   # page/size, sort, filter parsing
│   │   │   ├── phone.py        # Egyptian phone normalisation
│   │   │   ├── arabic.py       # Arabic text normalisation for search
│   │   │   └── clock.py        # injectable now(), Africa/Cairo helpers
│   │   ├── db/
│   │   │   ├── base.py, session.py, mixins.py
│   │   │   ├── audit.py        # before_flush audit capture
│   │   │   └── repository.py   # BaseRepository (soft delete, scoping, paging)
│   │   ├── modules/
│   │   │   ├── auth/           # each module: router.py service.py repository.py
│   │   │   ├── users/          #              models.py schemas.py deps.py
│   │   │   ├── inventory/      # projects, plots, buildings, floors, units, price lists, land owners
│   │   │   ├── contacts/
│   │   │   ├── leads/          # capture API, scoring, assignment, pipeline, site visits
│   │   │   ├── sales/          # holds, reservations, contracts, occupancy
│   │   │   ├── finance/        # plan templates, schedules, payments, statements
│   │   │   ├── brokers/        # companies, agents, commission rules, commissions, portal
│   │   │   ├── activities/     # activities + timeline
│   │   │   ├── notifications/
│   │   │   ├── reports/        # dashboards + Excel export
│   │   │   ├── documents/      # upload/download, storage backend (local volume, S3-ready)
│   │   │   └── audit/
│   │   ├── workers/
│   │   │   ├── celery_app.py   # + beat schedule
│   │   │   └── tasks/          # holds.py, installments.py, reminders.py, email.py
│   │   └── templates/          # Jinja2: PDF statement/receipt, emails (ar/en)
│   ├── scripts/seed.py         # Sadat City projects, Arabic names, EGP prices
│   └── tests/
│       ├── conftest.py         # real Postgres (testcontainers / CI service), transactional fixtures
│       ├── factories/
│       ├── unit/               # pure logic: phone, schedules, scoring, permissions
│       └── integration/        # services + API, concurrency tests
│
└── frontend/
    ├── Dockerfile
    ├── package.json            # next 14, tanstack-query, next-intl, shadcn, dnd-kit, recharts
    ├── playwright.config.ts
    ├── e2e/                    # reservation.spec.ts, payment.spec.ts
    ├── messages/ar.json, en.json
    └── src/
        ├── app/[locale]/
        │   ├── (auth)/login/
        │   ├── (app)/          # staff app shell (sidebar, RTL)
        │   │   ├── dashboard/  projects/  units/  leads/  pipeline/
        │   │   ├── contacts/  reservations/  contracts/  finance/
        │   │   ├── brokers/  reports/  settings/  audit/
        │   └── (broker)/portal/  # limited broker portal
        ├── components/ui/      # shadcn (RTL-safe, logical props ms-/me-/ps-/pe-)
        ├── features/<module>/  # hooks (TanStack Query), components, forms (zod)
        ├── lib/api/            # typed client generated from OpenAPI (openapi-typescript)
        └── lib/format.ts       # EGP currency, Cairo dates, digits
```

---

## 4. Notable technical choices

- **Arabic search:** an immutable SQL function `ar_normalize()` strips diacritics and tatweel and unifies أ/إ/آ→ا, ة→ه and ى→ي. Its output feeds a `tsvector` built with Postgres' built-in `arabic` snowball config plus `simple` for names. `pg_trgm` handles partial names and phone suffixes. The same normalisation runs on the query string.
- **PDFs** (client statement, receipt) use WeasyPrint and HTML templates, because it shapes Arabic and RTL correctly. ReportLab does not.
- **Excel** uses openpyxl with right-to-left sheet view for Arabic exports.
- **Error format** is RFC 7807 `application/problem+json` with a stable `code` (e.g. `UNIT_NOT_AVAILABLE`) that the frontend translates.
- **Lead capture API:** `POST /api/v1/public/leads` takes an API key header and an optional HMAC signature (for the WhatsApp bot). It is idempotent by `(source, external_ref)` and rate limited per client.
- **Frontend API types** are generated from FastAPI's OpenAPI, so backend and frontend cannot drift.
- **Extra compose service `beat`** (Celery beat) is needed for auto-release and overdue jobs. Mailpit is added under a `dev` profile so emails are visible locally.

---

## 5. Delivery phases (one commit each, more within large phases)

| # | Phase | Main output |
|---|---|---|
| 0 | Scaffold | git init, compose, Makefile, CI skeleton, FastAPI + Next.js shells, /health, logging, error format |
| 1 | Platform core | users/teams, JWT + refresh rotation, RBAC, audit hook, soft delete, pagination/filter/sort, RTL app shell + login |
| 2 | Inventory | projects → units, owner share, price lists + versions, availability grid |
| 3 | Contacts & leads | phone normalisation, duplicates, scoring, round-robin, capture API, Arabic search |
| 4 | Pipeline & activities | Kanban (dnd-kit), stage history, site visits + reminders, activities, timeline |
| 5 | Holds, reservations, contracts | locking, occupancy + status triggers, auto-release job, discount approval + `approval_requests`, document upload |
| 6 | Finance | plan templates, schedule generation, payments/allocations, charges, late penalties + waivers, overdue job, PDF statement |
| 7 | Brokers | companies/agents, commission rules + commissions, broker portal |
| 8 | Contract lifecycle | cancellation + refunds + commission cancel/clawback, transfer (تنازل), handover → delivered |
| 9 | Notifications | in-app + email, preferences, all triggers |
| 10 | Dashboards & exports | sales, inventory and finance dashboards per role, Excel exports (right-to-left sheets for Arabic) |
| 11 | Hardening & docs | seed data, Playwright flows, coverage ≥70% on services, README/ERD/API docs |

---

## 6. Agreed defaults

1. **Digits:** the Arabic UI uses Western digits (0-9), which is common in Egyptian business software. Arabic-Indic (٠-٩) can be a user setting.
2. **Owner-share units** are fully outside sales. An Admin can "release" one back to inventory, for example when the owner asks Eshbelia to sell it. That action is audited.
3. **Contracts without a prior reservation** are allowed (direct cash deal) but still go through the same lock and occupancy row.
4. **Maintenance deposit** (وديعة الصيانة) is part of plan templates as its own installment kind.
5. **Joint buyers** are supported through `contract_parties`.
6. **One commission per contract.** Broker lead protection lasts 90 days.
7. **File storage** is a local Docker volume behind a storage interface, so S3 or MinIO can be swapped in later without code changes.
8. **Transfer approval** is done by a Sales Director (or Admin), the same as cancellation. A transfer also needs no overdue installments, which is configurable.
9. **`delivered` takes precedence over `sold`** for unit status. Whether a contract is fully paid is always read from `contracts.fully_paid_at`.
10. **Payment allocation order** defaults to principal first (oldest installment, then its penalty), configurable.
11. **Unsigned drafts with no payments** can be voided by a Sales Manager without the cancellation approval flow.

---

## 7. Changes in v2 (approved 2026-12-22)

| # | Change | Where |
|---|---|---|
| 1 | Contract cancellation: reason, penalty %, refund amount, refund payments (negative), commission auto-cancel or clawback, unit and occupancy released, Sales Director approval, audited | §2.4, §2.5, §2.6 |
| 2 | Unit transfer (تنازل): new buyer(s), transfer fee charge, ownership history in `contract_parties`, remaining installments kept | §2.4 |
| 3 | Late payment penalties: % or fixed per day/month after grace, idempotent recompute by the overdue job, Finance waiver with reason | §2.5 |
| 4 | Discount approval: per-role limits in `system_settings`, `pending_approval` status, `approval_requests` | §2.4 |
| 5 | Lead stages `reservation`, `contract` and `won` set only by sales events. Kanban and API block manual moves into or out of them | §2.3 |
| 6 | `units.status` kept in sync with `unit_occupancy` by DB triggers, with a guard against direct writes. `sold` = fully paid, new `delivered` status | §2.2, §2.4 |
| 7 | Duplicate phone becomes a soft stop with attach or merge, plus an explicit shared-number flag enforced by composite FK and partial unique index | §2.3 |

---

## 8. Decisions made while building Phase 1

| Topic | Decision |
|---|---|
| Access token | JWT (HS256), 15 minutes, kept in memory by the web app only, never in storage. |
| Refresh token | Opaque random token, stored hashed, rotated on every use, 14 days (configurable). Reusing an old one revokes the whole session family; a 30-second grace window covers two tabs refreshing at once. |
| Refresh cookie | `esh_refresh`: httpOnly, `SameSite=Strict`, path `/api/v1/auth`, `Secure` in production. Refresh and logout also need the header `X-Requested-With: eshbelia` (CSRF). |
| Temporary passwords | Accounts created or reset by an admin get `must_change_password`; the app shows nothing else until it is changed. A reset ends all of that user's sessions. |
| Passwords | argon2id; at least 10 characters with a letter and a digit. |
| Rate limits | Redis fixed windows: 120 requests a minute per IP when signed out, 600 per user when signed in; sign-in allows 20 attempts a minute per IP and 5 failures per email in 15 minutes. If Redis is down, limits fail open and a circuit breaker skips Redis for 5 seconds so requests stay fast. |
| Optimistic locking | Every update sends the `version` it read. A stale one returns 409 `VERSION_CONFLICT`; the UI refreshes the record and asks the user to redo the change. |
| Database conflicts | Any unique or foreign-key violation that slips past service checks returns 409 `CONFLICT` with the constraint name, never a 500. |
| Client IP | Taken from `X-Forwarded-For`. The Next.js proxy forwards it, so production must sit behind a reverse proxy that overwrites that header. |
| Demo data | `make seed` creates 10 staff (admin, sales director, two managers, four agents, finance, viewer) and two Sadat City teams; Phase 2 adds projects and units. |

## 9. Decisions made while building Phase 2

| Topic | Decision |
|---|---|
| Unit status guard | The `trg_units_status_guard` trigger rejects any `units.status` that the row's data does not imply, by calling `units_expected_status()`. In Phase 2 that function only knows `available` and `owner_share`. Phase 5 replaces the function so it also reads `unit_occupancy`; the trigger itself stays as it is. |
| Owner share | Only an available unit on a partnership plot can be given to one of that plot's partners. Its price is cleared and it never shows in sales searches as for sale. Putting it back on sale needs a reason, which goes in the audit log (`POST /units/{id}/owner-share/release`), and the unit is priced again from the active list. A plot's partners can hold at most 100% in total. A partner who still holds units can't be removed. |
| Partner and owner privacy | Land owners and plot partnerships are visible only to roles with `owner_share:manage` (admin). Other roles see owner-share units but not the partnership details. National IDs are encrypted with AES-GCM (`FIELD_ENCRYPTION_KEY`; production refuses to start without a strong key), and only the last four digits are ever returned. |
| Floors | A building's floors are generated from its counts: basements are negative levels, the ground floor is 0 and the roof is top + 1. Lowering a count never deletes a floor that still has units (409 `FLOOR_HAS_UNITS`). |
| Bulk units | You design one typical floor and copy it across a range of levels. Codes follow `{building}-{floor}{unit}` (for example `A-301`, `A-G01`, `A-R02`, `A-B101`). Codes that already exist are skipped and listed in the result. |
| Pricing rules | Each price list stores its rules as JSON: a base price per m², a garden/roof price per m², a price adjustment per floor level and for the roof, adjustments by view, unit type and finishing, and a rounding step for the total (1 to 10,000 EGP, half up). Total = price per m² × area + outdoor price per m² × outdoor area. Manual prices can be kept when the list is recalculated. |
| Activation | Only a complete draft can be activated: every unit that is for sale must have a price. Activation starts today (Cairo time), archives the previous active list (its end date becomes yesterday), and copies the prices onto the units in the same transaction. The units' current price is denormalised onto the unit row for fast search. Units created or edited later are priced from the active list's rules. |
| Overlapping lists | Postgres blocks two active lists for one project with overlapping dates (`EXCLUDE USING gist`, which needs btree_gist). A local database without btree_gist can skip this constraint only when `MIGRATIONS_SKIP_MISSING_EXTENSIONS=1` is set. The Docker image always has the extension, and the service locks the project during activation either way. |
| Draft visibility | Draft price lists are visible only to roles with `prices:manage` (admin, sales director). Everyone else sees active and archived lists. |
| Search | Units are searched by code (case-insensitive). Projects and land owners use the same Arabic-normalised search as Phase 1, so a `tsvector` column on units was not needed. |
| Deferred | `plot_partnerships.agreement_document_id` arrives with document upload in Phase 5. |

## 10. Decisions made while building Phase 3

| Topic | Decision |
|---|---|
| Lead fields | `phone_call` was added as a source (most Egyptian inquiries start with a call) and `bedrooms_min` as an interest field. Nationality is stored as an ISO two-letter code (`EG` by default) rather than an enum. Lost reasons and stage history arrive with the pipeline in Phase 4; `unit_id` and `won_at` with reservations and contracts in Phase 5; `broker_agent_id` with brokers in Phase 7. |
| Duplicate check | `GET /contacts/phone-check` runs while the user types a number. For each contact that has it, the answer gives the name and open leads only if the caller may see that contact; otherwise it gives just the name of the colleague handling it, so an agent can ask without seeing another team's client. Saving anyway returns `409 CONTACT_PHONE_EXISTS` with the same matches. The forms then offer to attach the lead to the existing contact or, with `contacts:share_phone`, to flag the number as shared with a reason. |
| Merge | Either record can be kept. Phones and leads (and referrals) move to the kept contact, its empty fields are filled from the other one, and the other is soft-deleted with `merged_into_id` set. A snapshot of it (without the national ID) goes in `contact_merges`. Merging a "needs review" record into the right person is itself the review, so that flag is not carried over. |
| Search | Contacts are found by name, email or any run of three or more digits of a phone number. Names are matched on a generated `search_text` column (`ar_normalize()` of both names and the email), so أحمد, احمد and إحمد match each other. Production uses trigram (`pg_trgm`) indexes for both. The local Windows database has no `pg_trgm`, so the migration skips those indexes only when `MIGRATIONS_SKIP_MISSING_EXTENSIONS=1`; queries are the same either way. |
| Scoring | Points per source (walk-in and referral highest, paid ads lowest), plus points for choosing a project, a unit type and a budget, a budget that reaches the project's cheapest available unit, the payment method, an email and each re-inquiry. Totals are capped at 100; hot ≥ 70, warm ≥ 40. Every value lives in the `lead_scoring` setting, and the lead keeps its `score_breakdown` so the UI can show why. Editing the interest recalculates the score. |
| Assignment | An agent's own leads stay with them. A manager's leads go round-robin within their own team. Everything else, including the capture API, is routed by the `lead_routing` setting (a team per project, a default team, and an auto-assign switch) and then round-robin among the team's active members who take leads. The cursor row is locked (`FOR UPDATE`), so concurrent captures don't hand two leads to the same person by mistake. With auto-assign off, leads wait unassigned in the team's queue. |
| One open lead | A contact can have one open lead per project (or one with no project). Creating another returns `409 OPEN_LEAD_EXISTS` with the existing lead's id when the caller can see it. |
| Capture API | `POST /api/v1/public/leads` with `X-API-Key: esk_<prefix>_<secret>`. Keys are stored as SHA-256 hashes and shown once. A key can require an HMAC signature: `X-Eshbelia-Timestamp` (Unix seconds, ±5 minutes) and `X-Eshbelia-Signature: sha256=<hex HMAC of "timestamp.body">`, with the secret stored encrypted. Each key is limited to 60 requests a minute. `external_ref` makes resubmissions idempotent (`status: duplicate`). |
| Re-inquiries | A capture for a contact who already has an open lead on that project is added to that lead: the inquiry (time, source, message, UTM) is appended to `source_meta.inquiries` (last 20 kept), `inquiry_count` goes up, empty interest fields are filled and the lead is rescored. Phase 4 turns these into activities and notifies the owner. A capture on a shared number with several contacts creates a new contact flagged `needs_review`. |
| Transactions | Phase 3 services only flush. Each router commits once at the end (`committed()`), so a request is a single transaction even when it creates a contact, its phones and a lead together. |

## 11. Decisions made while building Phase 4

| Topic | Decision |
|---|---|
| Stage changes | `PATCH /leads/{id}/stage` with the lead's `version`. Moving into or out of reservation, contract or won returns `422 STAGE_SYSTEM_MANAGED` (change 5): only hold, reserve and contract services set them, from Phase 5. Every move writes a `lead_stage_history` row with the seconds spent in the previous stage, and the lead's own creation is the first row. Moving back along the funnel by hand is allowed. |
| Lost | Needs an active reason a person may pick (`LOST_REASON_REQUIRED`, `LOST_REASON_INVALID`), plus optional notes; a CHECK keeps a lost lead from having no reason. Marking a lead lost cancels its scheduled visit. Reopening is refused with `OPEN_LEAD_EXISTS` when the contact already has another open lead for the same project. The system reason "contract cancelled" can't be picked or turned off. Reasons are managed at `/lost-reasons` (admin). |
| Automatic moves | Logging a real conversation moves a new lead to contacted (not an unanswered call). Completing a site visit moves the lead to site visit. Automatic moves only go forward, never out of lost, and are marked `is_system` in the history. |
| Board | `GET /pipeline/board` returns every stage with its total and the first 30 cards (by score), each with its next visit and next open task. Won and lost show only leads closed in the last 30 days. The Kanban (dnd-kit) moves a card at once and rolls back if the API refuses; locked columns take no drops and their cards can't be dragged. Every card also has a menu with the same moves for keyboard and screen-reader users. The unused `leads.position` column was dropped: cards are ordered by score, not by hand. |
| Site visits | One scheduled visit per lead (partial unique index). It can't be booked in the past, and an agent can't be double-booked unless the booking says `allow_overlap`. Rescheduling counts the moves and resets the reminders. A visit can be marked completed or no-show only once its time has come; cancelling needs a reason. |
| Reminders | Celery beat runs `pipeline.visit_reminders` every 5 minutes. It locks due visits with `FOR UPDATE SKIP LOCKED`, sends the agent a notice 24 hours and 1 hour before, and stamps each so it's never sent twice. Notices go through a `Notifier` interface that only logs for now; Phase 9 plugs in in-app and email delivery. |
| Activities | Calls (direction, outcome, duration), WhatsApp, meetings, emails, notes and tasks, attached to a lead (its contact is filled in) or to a contact alone. Tasks need a title, a due time and an owner; agents can only give tasks to themselves, managers within their team. The author or a manager can edit or delete an activity; a task's owner can only mark it done. |
| Inquiries | Web-form inquiries became `inquiry` activities (inbound, read-only, with source and UTM in `meta`). The migration moved the `source_meta.inquiries` lists into activities and back on downgrade. A re-inquiry notifies the lead's owner. |
| Timeline | `GET /leads/{id}/timeline` and `/contacts/{id}/timeline` merge activities, stage moves, visits and audit-log edits of the lead (owner, interest, budget, notes…) in one SQL `UNION ALL`, newest first and paginated. The contact timeline covers the leads the caller can see plus activities on the contact itself. |
| Agenda | `/agenda` lists upcoming and overdue scheduled visits by day, and open tasks by due time. Managers can switch between their own and their team's. |

## 12. Decisions made while building Phase 5

| Topic | Decision |
|---|---|
| Unit status | `unit_occupancy` (one row per occupied unit) is the only writer of `units.status` for sale stages: trigger `trg_occupancy_sync_unit` copies its stage, and `units_expected_status()` rejects any direct `UPDATE units SET status` that disagrees (`unit_status_inconsistent`). An owner-share unit can't be occupied (`unit_owner_share`). Hold, reservation and contract rows and the occupancy row change in one transaction. |
| Locking | Lock order is lead → unit → hold / reservation / contract. Request handlers take the unit with `FOR UPDATE NOWAIT`, so a second click on a busy unit gets `409 UNIT_LOCKED` (reason `busy`) at once instead of queueing; the expiry job uses `SKIP LOCKED` and never waits. Partial unique indexes (one active hold, one active reservation, one live contract per unit) back the locks up and map to `409 UNIT_NOT_AVAILABLE`. A test fires 8 parallel requests at one unit and expects exactly one success. |
| One sale per lead | A lead holds, reserves or contracts one unit at a time (`LEAD_HAS_SALE`); a buyer who wants two units gets two leads. Marking a lead lost releases its hold. Holding or reserving needs a priced unit (`UNIT_NOT_PRICED`). |
| Holds | Length comes from `hold_duration_minutes` (48 hours by default), overridable per project. Reserving the same lead's held unit converts the hold; another lead can't reserve it. |
| Reservations | Freeze the unit's current price and price list. The deposit can't exceed the price; receipt numbers are unique among live reservations (`CODE_TAKEN`). Validity comes from `reservation_validity_days` (per project). Extending is an edit of `expires_at`; cancelling needs a reason and moves the lead back to negotiation. The deposit becomes a payment record in Phase 6 (`deposit_payment_id` stays empty until then). |
| Expiry job | Celery beat runs `sales.expire_holds_and_reservations` every minute: batches of 200, `SKIP LOCKED`, one commit. Expired reservations move the lead back to negotiation. |
| Numbers | `ESH-R-YYYY-000001` and `ESH-C-YYYY-000001` come from an atomic upsert on `number_sequences (kind, year)` in the same transaction, so they are gapless; the year is the Cairo year. |
| Lead stages | Set only by sales events (change 5): reservation → reservation, contract drafted → contract, signed → won (and `leads.won_at`), reservation cancelled or expired → negotiation. Voiding a draft puts the lead back on reservation if its reservation is still valid, otherwise negotiation. |
| Contracts | From an active reservation (its frozen price), or directly for a lead and a free or self-held unit. Buyers are `contract_parties` with shares adding to 100% that must include the lead's contact (`PARTY_SHARES_INVALID`). Only draft and pending-approval contracts can be edited or voided; signing needs a draft, can't be in the future, and may attach the signed scan (a `contract_pdf` document of the same contract). Voiding an unsigned draft is `contracts:void`, a new permission for managers and above; cancelling a signed contract is Phase 8 (§15). |
| Discount approval | The discount % is `discount * 100 / list price`, rounded half-up to 4 places (same as the generated column). Above the editor's `discount_limits` entry the contract becomes `pending_approval` with an `approval_requests` row. An approver needs a limit at least as high and can't approve their own request (`APPROVAL_OVER_LIMIT`, `APPROVAL_OWN_REQUEST`). `contracts.discount_approval_id` points at the decided request; a rejection blocks signing until the discount changes, and changing the discount withdraws pending requests. A signer whose own limit covers the discount needs no request. |
| Documents | One owner per file (contract, reservation, contact, unit or plot), checked by a CHECK. Files are sniffed by their first bytes (PDF, JPEG, PNG, WebP), never trusted by name or header, capped at 20 MB, and stored as `YYYY/MM/uuid.ext` behind a `Storage` interface (local disk now). Access follows the owner record's permissions; downloads are sent with `nosniff` and a sandbox CSP. A document used as a contract's signed copy or a partnership agreement can't be deleted (`DOCUMENT_IN_USE`). `plot_partnerships.agreement_document_id` links the signed partnership agreement. |
| Project settings | Per-project overrides live in `project_settings (project_id, key)`, for keys marked overridable; `GET/PUT /projects/{id}/settings`. |
| ERD changes | `approval_requests.required_role` was dropped: the decision rests on `required_discount_pct` against each approver's limit. `approval_requests.request_notes`, `documents.plot_id` and `documents.title` were added. `handover_document_id` arrives with handover in Phase 8. |
| UI | Lead page: a Sale card to hold, reserve or draft a contract, showing the hold or reservation and its expiry. Unit drawer: who has the unit, and hold or reserve buttons for an available one. New pages: Reservations (edit, extend, cancel, draft contract), Contracts and contract detail (price breakdown, buyers, approvals, documents, sign, void) and Approvals. |

## 13. Decisions made while building Phase 6

| Topic | Decision |
|---|---|
| Plans | `payment_plan_templates` are cash, installments (down %, count, frequency, first-due offset) or custom (`payment_plan_template_items`: kind, % of net price, months from start; lines must add up to 100%). Maintenance is never a line: it comes from `maintenance_deposit_pct` and its own offset, and fills `contracts.maintenance_deposit` when that is 0. Templates can be project-specific or global; `plan_type` and project are fixed after creation. |
| Contract plan | One `payment_plans` row per contract, chosen while the contract is draft or pending approval, from a template and start date or from explicit lines that add up to net price + maintenance. A template plan is rebuilt when the discount or maintenance changes; an explicit plan isn't, so signing then fails with `PLAN_OUT_OF_DATE`. Signing without a plan fails with `PLAN_REQUIRED`; after signing the plan is frozen (`PLAN_FROZEN`). |
| Amounts | Shares are rounded to whole pounds and the last line takes the remainder, so the lines always add up exactly. Months are added calendar-wise (31 Jan + 1 month = 28/29 Feb). |
| Deposit | Creating a reservation records its deposit as a receipt (`ESH-P-YYYY-000001`, gapless per Cairo year) with method cash, bank transfer, card or InstaPay: no cheques, since a deposit must be real money before it blocks a unit. At signing it is linked to the contract and allocated to the earliest lines, dated the day it was paid. |
| Ledger | Money is append-only. `payment_allocations` rows tie a payment to an installment or charge; reversals and bounces add negative rows. `paid_amount` is always the sum of allocations. Payments settle the oldest open lines first; `allocation_order` decides whether penalties go before principal. A payment larger than what is owed (less pending cheques) is refused (`PAYMENT_TOO_LARGE`, with `max`). |
| Corrections | A payment is corrected by a reversal receipt (negative amount, `reversal_of_id`), never edited or deleted. Pending or bounced cheques and reversals themselves can't be reversed. Refunds exist only for the deposit of a cancelled or expired reservation, up to the amount still held, and not by cheque. |
| Cheques | Recorded with number, bank and date. With `cheque_allocate_on = cleared` (default) the money is allocated when Finance marks it cleared, dated the clearing day; a bounce removes whatever it paid and penalties resume. |
| Late penalties | Policy `late_penalty` (pct or fixed, per day or month, grace days, cap as % of the installment) is copied into `payment_plans.penalty_policy` at signing, so later setting changes don't touch signed contracts. Accrual starts the day after due date + grace and is recomputed from the allocation history each run: a payment stops accrual on its own day. Monthly rates accrue daily at rate/30. One `late_penalty` charge per installment; its amount never drops below what was paid plus waived. |
| Waivers | `charges:waive` (Finance and above) waives part or all of an open charge with a reason, recorded in the audit log. A waived amount stays waived even if the penalty grows later. |
| Overdue job | Celery beat runs `finance.overdue_and_penalties` daily at 01:00 Cairo: each signed contract is locked with `SKIP LOCKED` and committed on its own, so one bad contract can't block the rest. It is idempotent; `POST /collections/run-overdue` runs it on demand. An installment is overdue after `overdue_grace_days`. All job wrappers now run their coroutine through `app.workers.runner.run_async`, which uses the selector event loop on Windows (psycopg's async mode can't use the default proactor loop), so a worker also runs outside Docker there. |
| Sold | A contract is fully paid when every non-cancelled installment is paid or waived (charges don't count). Then `fully_paid_at` is set and the unit's occupancy moves to sold (change 6); a reversal or bounce moves it back to contracted. Handover (delivered, Phase 8) wins over both. |
| Statement | `GET /contracts/{id}/statement` (JSON) and `/statement.pdf?lang=ar|en`, drawn with reportlab; Arabic is shaped with arabic-reshaper and python-bidi. The font comes from `PDF_FONT_PATH`, else DejaVu or Noto on Linux, Arial or Tahoma on Windows; the API image installs `fonts-dejavu-core`. |
| Naming | The Postgres enum for how money moved is `payment_channel` (and `PaymentChannel` in the frontend), because `payment_method` was already the lead's cash/installments preference. |
| Permissions | `plans:manage` (templates), `payments:read` (statements, payments, collections; also given to sales roles for their own scope), `payments:record` (payments, cheques, refunds, charges, the overdue run), `payments:reverse` and `charges:waive`. Agents choose a contract's plan through `contracts:manage`. Lists follow the same data scope as contracts. |
| UI | Contract page: totals, plan picker with a live preview, schedule, payments (record, reverse, clear or bounce cheques), charges (add, waive) and the statement PDF. New pages: Collections (totals, due and overdue lines, run now), Payments and Payment plans. The reserve dialog asks how the deposit was paid; the reservations list shows the deposit receipt and a refund action. |

## 14. Decisions made while building Phase 7

| Topic | Decision |
|---|---|
| Schema | As §2.6, plus: `broker_companies` has `name_en`, email, address, notes and a unique live Arabic name and register number; agents have a unique live phone. `leads` gains `broker_company_id`, `broker_agent_id` and `broker_registered_at`; a composite FK keeps the agent inside the lead's company, and a CHECK allows a company only when `source = broker`. `commissions` also snapshots `basis` and `eligible_after_collected_pct` and records approval, payout (`paid_on`, reference) and cancellation (reason required). There is one live commission per contract. |
| Broker logins | A broker user is linked to exactly one agent (`users.broker_agent_id`, CHECK `(role = broker) = (agent is set)`, one login per agent). Broker users have no team. Changing the agent revokes their sessions. An inactive agent can't use the portal (`BROKER_AGENT_INACTIVE`), and a staff account (admin included) gets 403 there. |
| Crediting a lead | Staff choose the company and agent on a broker-source lead. The company must be active and the agent must belong to it and be active. Changing the company clears the agent and restarts the protection clock. Once a commission exists on any of the lead's contracts, the broker can't change (`BROKER_LOCKED`). |
| Protection | A registration protects the client for setting `broker_protection_days` (default 90) from `broker_registered_at`. The portal refuses a phone that matches an open lead that is Eshbelia's own, already this company's, at reservation or contract stage, or another broker's still inside protection. |
| Neutral answer | Every refusal is the same `409 CLIENT_ALREADY_REGISTERED`, never saying whose client it is. Staff don't use this path: they have the duplicate tools of Phase 3. |
| Takeover | If another broker's protection has lapsed on an open lead for the same project, the registering company takes that lead over instead of creating a duplicate. The takeover is logged on the timeline and in the audit log (reason `broker_protection_ended`), and the assigned agent is notified. Otherwise a new lead is created (source broker, routed by the normal round-robin), reusing the one matching contact. When several contacts share the number, a new contact is created and flagged for review. |
| Privacy | The portal shows the name and phone the broker submitted (`source_meta.portal`), not Eshbelia's contact record, plus the stage, assigned sales agent, latest contract and commission. It lists only available, priced units. |
| Agreements | A suspended company, or one whose `agreement_end` has passed, can't register clients (`BROKER_SUSPENDED`). Existing clients and commissions are untouched. Companies and agents with clients, commissions or a login can't be deleted (`IN_USE`): suspend or deactivate instead. |
| Rules | Each of company, project and unit type is either set or null (null = any). At signing, the rule valid on the contract date with the highest specificity wins, with company (4) > project (2) > unit type (1), and the newest `effective_from` breaks ties. Two rules with the same scope can't overlap in dates (`COMMISSION_RULE_OVERLAP`, checked under an advisory lock). Editing or deleting a rule never changes commissions already created. |
| Commission | Created inside `sign_contract`, before the deposit is allocated, for a lead credited to a company; it is idempotent. Base = net or list price; amount = base × rate, rounded half-up to piastres. With no matching rule it is still created at 0% on net price, so Finance can set the rate (`adjust`) instead of the sale going unrecorded. |
| Eligibility | Collected % = paid on non-cancelled installments, excluding the maintenance deposit, ÷ net price. `Ledger.refresh` (after every payment, reversal, cheque clearing or bounce) moves an open commission between pending and eligible, so a bounce can make it pending again. |
| Payout flow | `commissions:manage` (Finance and Admin): eligible → approved → paid (`paid_on` not in the future, plus a reference). Cancel from pending, eligible or approved with a reason. Adjust the rate or basis (with a reason) only while pending or eligible. Every step is audited. Cancellation of the contract, and clawback after payout, are in §15. |
| Permissions | `brokers:read` (all staff roles, for pickers and lists), `brokers:manage` (companies, agents, rules: Sales Director and Admin), `commissions:manage` (Finance and Admin), `broker_portal:access` (Broker only). Staff commission lists follow the contracts' data scope. |
| UI | Staff: Broker companies (list, detail with agents and portal-login status), Commission rules, Commissions (totals by status, approve/pay/cancel/adjust), a commission card on the contract page, broker pickers on the lead form and lead page, a broker filter on the leads list, and an agent picker in the user dialog for the broker role. Broker users are sent to `/portal` (overview, my clients, projects with available units, commissions) and can't open staff pages. |

## 15. Decisions made while building Phase 8

| Topic | Decision |
|---|---|
| Schema | New tables `cancellation_reasons` (six seeded in the migration, editable by `settings:manage`), `contract_cancellations` and `contract_transfers` (`T-…` numbers, buyers before and after kept as JSONB snapshots). One live cancellation per contract (unique where not rejected or withdrawn) and one pending transfer. `approval_requests` points at the cancellation or transfer (CHECK: the kind matches the id), `payments.cancellation_id` ties refunds to their cancellation, `contract_charges.transfer_id` ties the fee to its transfer and `contract_parties.transfer_id` marks buyers who came in by transfer. `contracts` gains `handed_over_by_id`, `handover_document_id` and `handover_notes`; `commissions` gains `clawback_due_at`, `clawed_back_at`, `clawed_back_on` and `clawback_reference`. CHECKs keep the money consistent (penalty + refund = total paid, refunded ≤ refund, refunded only after approval). |
| Cancellation request | `contracts:request_cancellation` (every selling role, within their data scope) on a signed contract. The deduction is a % of the money actually received (receipts and reversals, cleared cheques only), defaulting to setting `cancellation_penalty_pct` (10%, per project). A request is refused while cheques are still pending (`CHEQUES_PENDING`), a transfer is pending, or the unit has been handed over (`CONTRACT_HANDED_OVER`). The contract becomes `cancellation_pending`: no payments can be recorded until it is decided. A cancellation document is optional. |
| Cancellation approval | `contracts:approve_cancellation` (Sales Director and Admin), never on one's own request. The approver can change the deduction as a % or as the refund amount (not both). Approval re-reads the money received, then in one transaction: the contract is cancelled (reason and notes copied to `cancel_reason`), unpaid installments and open charges are cancelled, the unit is vacated, the lead goes to lost with the system reason `contract_cancelled`, and the commission is cancelled, or set to `clawback_due` if it was already paid. Rejecting or withdrawing (the requester or an approver) returns the contract to signed. |
| Refunds | Recorded by `payments:record` against an approved cancellation, in parts if needed, by any method including cheque (a cheque needs its number), up to what is still owed (`REFUND_TOO_LARGE`). Each is a `refund` payment with a negative amount, paid to the contract's buyer. The cancellation becomes `refunded` when the refund is paid in full. Reversing a refund reopens it to `approved`. Receipts on a cancelled contract can't be reversed. |
| Clawback | A commission paid before the contract was cancelled becomes `clawback_due`; Finance records the money coming back (`POST /commissions/{id}/clawback`, date and reference) and it becomes `clawed_back`. |
| Transfer (تنازل) | `contracts:request_transfer` names the new buyers and shares (the first is the main buyer), the effective date (between the last ownership change and today) and the fee, defaulting to setting `transfer_fee` (% of net price or fixed, per project). With `transfer_requires_no_arrears` (default on) a contract with overdue installments can't be transferred (`TRANSFER_ARREARS`). New buyers must differ from the current ones (`TRANSFER_SAME_BUYERS`). |
| Transfer approval | `contracts:approve_transfer` (Sales Director and Admin), never on one's own request. Approval applies it at once: there is no separate "approved" state. The current parties get `valid_to` = effective date and the new ones are inserted with `valid_from`; the contract and the unit's occupancy move to the new main buyer; the fee becomes a `transfer_fee` charge due on the effective date. Installments, payments and history stay on the contract. A note is written on the timeline of each old and new buyer. |
| Handover | `contracts:handover` (Sales Director, Finance, Admin) on a signed contract, dated between signing and today, with an optional handover document. The unit's occupancy moves to `delivered`, which wins over sold. A handed-over contract can't be cancelled. |
| Approvals inbox | `/approvals` lists all three kinds with a kind filter. Cancellations and transfers are decided on the contract page, because they need their own figures: the generic approve/reject endpoints refuse them (`APPROVAL_KIND_MISMATCH`). |
| Statement | The statement lists the current buyers and, after a transfer, the former ones with the date they left (JSON `former_parties`, and a line in the PDF). |
| UI | Contract page: request cancellation (reason, deduction %, live refund preview), request transfer (contact search, shares, date, fee), hand over; a cancellation card (approve with an override, reject, withdraw, refunds paid and a record-refund dialog), a transfers card, a handover card, and former buyers marked in the buyers list. Commission card: record clawback. New pages: Cancellations, Transfers and Cancellation reasons. |

## 16. Decisions made while building Phase 9

| Topic | Decision |
|---|---|
| Delivery | A transactional outbox. `notify()` writes one `notifications` row per recipient in the same transaction as the business change, so a rolled-back action tells no one. A Celery job sends the emails every minute (`SKIP LOCKED`, 50 at a time). A failed email is retried up to 5 times, and one older than a day is dropped (`expired`); so is one whose recipient is no longer active. Mailpit catches the mail in development. `app/core/notify.py` (the Phase 4 placeholder) is gone. |
| Schema | `notifications` (recipient, kind, category, JSONB params, the entity it is about, read time, email status, attempts and last error; CHECKs: delivered somewhere, sent only with a time) and `notification_preferences` (user, kind, in-app, email). Stamp columns `expiry_notice_at` on holds and reservations and `due_notice_at` on tasks and installments make each reminder go out once; they are excluded from the audit log. The migration pre-stamps holds and reservations already inside their window. |
| Text | One catalogue in the backend (`notifications/catalog.py`) holds the Arabic and English title, body and settings label for each of the 31 kinds. Rows keep only facts (names in both languages, numbers, amounts, dates); text is rendered when read, in the user's language or `?lang=`, so switching language changes past notifications too. Each inserted value is wrapped in direction isolates, so a contract number in Arabic text, or an Arabic name in English, stays in order. Money reads "60,000.00 ج.م" / "EGP 60,000.00"; times are Cairo time. |
| Recipients | Named people (the lead owner, the assignee, the requester, the holder) or an audience. A *permission* audience is every active user whose role holds the kind's permission: roles that see everything always, team-scoped roles only for their own team's records, own-scoped roles never. A *broker* audience is the portal logins of the broker company. Discount requests go only to roles whose discount limit covers the requested %. Nobody is told about their own action. |
| Triggers | Leads: assigned (create, capture, assignment, portal registration), re-inquiry, broker takeover. Pipeline: visit reminders (24 h and 1 h before), task assigned, task due (1 h before). Sales: hold or reservation ending (2 h / 2 days before) and ended, discount requested / approved / rejected, contract signed, handed over. Finance: installment due within 7 days (08:00 daily), overdue (once per contract per run), payment received, cheque bounced. Brokers: commission eligible (Finance), approved and paid (the broker), cancelled, clawback due. Lifecycle: cancellation requested / approved / rejected, refund due, transfer requested / completed / rejected. Moving a deadline (extending a hold or reservation, changing a task's due time) re-arms its reminder. |
| Preferences | In-app is on by default for every kind; email is on by default only for the urgent ones (lead assigned, reservation ending, discount requested, cheque bounced, commission paid, clawback due, cancellation requested, refund due, transfer requested). Only choices that differ from the default are stored. Users see and change only the kinds their role can receive (`NOTIFICATION_KIND_UNAVAILABLE` otherwise). A kind switched off in both places isn't stored at all. |
| API | `GET /notifications` (unread only, category, paging), `GET /notifications/summary` (unread count, polled every 30 s), `POST /notifications/{id}/read` and `/unread`, `POST /notifications/read-all` (optionally one category), `GET`/`PUT /notifications/preferences`. Any signed-in user, their own rows only. |
| UI | A bell in the top bar of the app and the broker portal: unread badge, the latest six, mark all read, links to the full list and settings. `/notifications` (and `/portal/notifications` for brokers): all/unread, category filter, mark read or unread, paging. `/notifications/settings`: per-category tables of in-app and email switches, saved as they change, with "restore defaults". Opening a notification marks it read and goes to the lead, contract, agenda or commissions page. |
| Fixes | `requested_at` on cancellations and transfers now also gets a Python-side default, so two requests in one transaction keep their order. |

## 17. Decisions made while building Phase 10

| Topic | Decision |
|---|---|
| Definitions | **Leads in a period** are those created in it (Cairo dates). The **funnel** counts each lead at the furthest stage it reached, from its stage history and its current stage, so a lead that skipped a stage still counts there; lost leads are reported apart, with their reasons. **Won** means the contract was signed; **conversion** = won ÷ leads. **Contracted** = net price of live contracts (signed or cancellation pending) signed in the period; contracts later cancelled are reported apart. **Collected** = money received in the period, net of refunds and reversals, counting cheques only once cleared. **Collection rate** = paid ÷ due on installments of live contracts, leaving out waived and cancelled ones; reported for this month and to date. **Aging** buckets overdue amounts by days past due (1–30, 31–60, 61–90, over 90). **Sold** units are contracted, fully paid or delivered; the land owners' share is counted apart. |
| Scope | The same data scope as the lists: everything for Admin, Sales Director, Finance and Viewer; the team for a Sales Manager; their own leads (and those leads' contracts, installments and payments) for an agent. Inventory is not scoped: every staff role sees all units. Salespeople are credited by the lead's current owner, visits by whoever held them. Brokers get no reports (the portal has its own figures). |
| API | `GET /reports/overview` (home tiles), `/reports/sales?date_from&date_to&project_id&team_id`, `/reports/inventory?project_id`, `/reports/collections?project_id`, all with `reports:read` (every staff role). The sales period defaults to the last 12 months (from the first of the month 11 months back); it may span up to three years and must not end before it starts (`REPORT_PERIOD_INVALID`). The collections monthly series runs six months back to five ahead; the screen shows the 20 contracts most overdue. |
| Excel | `GET /reports/{sales,inventory,collections}.xlsx?…&lang=ar|en` with `reports:export` (managers, director, Finance, Admin; not agents or viewers). Built with openpyxl: one sheet per section plus every detail row (each contract signed, each available unit, every overdue contract). Arabic sheets are right to left; each sheet has a title, the filters in words and the time it was made (Cairo), a frozen header row, an auto-filter, number formats (EGP to two decimals, %, dates dd/mm/yyyy) and totals where they add up. File name `eshbelia-<report>-<lang>-<date>.xlsx`, sent `no-store`. Every export writes an `export` row to the audit log with the report, language and filters. |
| UI | A Reports section in the menu with Sales, Inventory and Collections tabs; filters in one row above the figures (period presets: last 12 months, this month, last 3 months, this year, custom dates; project; team for company-wide roles), kept in the URL. Stat tiles, then small charts built without a chart library: monthly columns (contracted vs collected, due vs paid), horizontal bars (funnel, sources, aging, lost reasons) and stacked bars per project. Charts follow the page direction, use a fixed four-colour series palette validated for colour-blind separation in light and dark, show a tooltip on hover or keyboard focus, and each has a "Show as table" view. The home page shows the overview tiles to anyone with `reports:read`. |
| Dependencies | `openpyxl` (and `types-openpyxl` for mypy). The reports' unit counts schema is `InventoryCounts`, so it doesn't clash with the inventory module's `StatusCounts` in OpenAPI. |

## 18. Decisions made while building Phase 11

| Topic | Decision |
|---|---|
| Stage-change notices | New kind `lead.stage_changed` (pipeline category, in-app only by default): when someone moves a lead to another stage by hand, its owner is told who moved it and from which stage to which, in their language. Moving your own lead tells no one. Stages set by sales events (reservation, contract, won) already have their own notices. Stage names for server-written text live in `leads/labels.py`, shared with the Excel export. |
| Security headers | Every API response carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`. Responses under `/api/` also get `Cache-Control: no-store` (personal and financial data) and `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, unless the route sets its own (document downloads keep their sandboxed policy and short private cache). The `/docs` pages keep working because they get no CSP. In production, `Strict-Transport-Security` is added. The web app already sends its own headers from `next.config.mjs`. |
| API docs | Every OpenAPI tag has a description; the README has an overview of the 213 endpoints by area and who may call them. |
| End-to-end tests | Playwright in `frontend/e2e`, run one at a time against a running, seeded stack: the Arabic sign-in page is right to left; a wrong password is refused; an agent sees their own figures without export or admin pages; an agent reserves a unit for a new lead (the lead moves to reservation by itself and the unit becomes reserved and leaves the available list); Finance records a cash payment and the statement and payments list show it. Setup (a fresh lead, a contract with money owed) goes through the API; the steps under test go through the screens. The seed password comes from `E2E_PASSWORD` or `SEED_USER_PASSWORD`, never from the code. `PW_CHANNEL` lets a developer use an installed Edge or Chrome. |
| CI | A new `e2e` job starts Postgres and Redis, migrates and seeds, runs the API and the production web build, installs Chromium and runs Playwright; on failure it uploads the report, traces and both servers' logs. |
| Docs | README: data model diagram (core of a sale), API overview, tests section, status. The detailed ERD stays in §2 here. |
