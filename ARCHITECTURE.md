# Purchase-to-Pay API — Architecture

How the system is built. Companion to [REQUIREMENTS.md](REQUIREMENTS.md) (the *what*) and
`interview_challenge_dev.md` (the brief). Requirement IDs (`C#`/`S#`) and error codes refer
to REQUIREMENTS.md and its Appendix A.

---

## Purpose

Give any builder a single, unambiguous technical blueprint — data model, module layout,
endpoint surface, response/error contract — so the implementation is consistent and an AI
agent (the primary consumer, per the brief) can call it predictably. This document fixes the
*structure*; REQUIREMENTS.md fixes the *behavior*.

## Strategy

- **Agent-first contract.** One response envelope, stable machine codes, next-action hints
  (C1). The shape never varies by endpoint.
- **Strict layering** (CLAUDE.md: business logic separate from transport). Three layers:
  `api` (HTTP) → `services` (business logic + invariant enforcement) → `domain`/persistence.
  No business rule ever lives in a route handler; no HTTP object ever reaches a service.
- **Typed boundaries.** Pydantic models in/out; no untyped dicts at the edge.
- **Money is `Decimal`** end-to-end, rendered as a 2-dp string only at the boundary (C2).
- **Invariants live in the service layer** and are enforced in code, never trusted from the
  caller (C13). Multi-write operations are transactional (all-or-nothing).
- **Boringly runnable.** In-memory SQLite, single process, deterministic seed, one command.

## Execution

### Tech stack
Python · FastAPI + Pydantic (typed contracts) · SQLAlchemy ORM · SQLite (in-memory) ·
Uvicorn · `Decimal` for money · pytest (+ httpx TestClient, hypothesis) for tests.
Rationale: matches the brief's suggested stack and CLAUDE.md's Python/Decimal conventions;
zero infra.

### Module layout
```
app/
  main.py              # app wiring: routers, startup seed, exception handler, middleware
  db.py                # engine + session (in-memory SQLite), per-request session
  seed.py              # deterministic seed: vendors, accounts, SKUs (C4)
  api/                 # TRANSPORT layer — routers + Pydantic request/response + envelope
    envelope.py        #   success/error/collection envelope, meta assembly (C1)
    health.py          #   GET /health (C5)
    purchase_orders.py #   C6 create, C7 submit, C8 receive, C9 detail
    invoices.py        #   C10 create, C11 match, C12 approve, GET /invoices/{id}
    vendors.py         #   GET /vendors, GET /vendors/{id}, S1 exposure
    skus.py            #   GET /skus
    agent.py           #   S3 POST /agent/execute
  services/            # BUSINESS layer — logic + invariant enforcement (no HTTP types here)
    po_service.py      #   create/submit/detail; status transitions
    receipt_service.py #   receive: accumulation, qty cap, atomic multi-line (C8)
    invoice_service.py #   create/match: 3-way match, exact equality (C10, C11)
    gl_service.py      #   approve: GAAP postings, balance, atomic close (C12)
    exposure_service.py#   S1
    credit_service.py  #   S2 background credit-limit recompute
    agent_service.py   #   S3 intent parse (stubbable) → calls the services above
  domain/
    enums.py           #   POStatus, InvoiceStatus, VendorCategory, AccountType
    models.py          #   SQLAlchemy entities (below)
    money.py           #   Decimal parse/quantize (ROUND_HALF_UP, 2dp), render to string (C2)
    state_machine.py   #   allowed transitions + guard helper (C13 #7)
    errors.py          #   AppError + the Appendix A code→(status,message,hint) registry
    idempotency.py     #   identity tuple, store, replay/conflict logic (C3)
  observability.py     # trace_id middleware: sanitize, generate, echo, structured log (C14)
tests/                 # see EVALS.md
```

**Layer-to-requirement map:** `api`+`envelope` → C1; `domain/money` → C2; `domain/errors` →
Appendix A; `idempotency` → C3; `seed` → C4; `health` → C5; `services/*` → C6–C12 + S1–S3;
`domain/state_machine` + cross-service checks → C13; `observability` → C14.

### Data model

Money columns are `Decimal` (SQLAlchemy `Numeric`), rendered to 2-dp strings at the edge.
Quantities are integers. The brief's six entities are present; additions are flagged.

| Entity | Key fields | Notes |
|---|---|---|
| `Vendor` | `id` (PK, e.g. `v-acme`), `name`, `payment_terms` (NET30/NET60), `category` (MATERIALS/SERVICES) **[ext]**, `is_active`, `credit_limit` **[ext, S2]**, `credit_hold` **[ext, S2]** | `category`/`credit_limit` are documented extensions (REQUIREMENTS §0) |
| `Account` **[ext]** | `code` (PK: `2000`/`5000`/`5100`), `name`, `type` (LIABILITY/EXPENSE) | chart of accounts; needed for GL postings |
| `Sku` **[ext]** | `sku` (PK), `description`, `default_unit_cost` | catalog/convenience + seed |
| `PurchaseOrder` | `id` (PK), `vendor_id` (FK), `status` (DRAFT/SUBMITTED/RECEIVED/CLOSED), `created_at` | |
| `POLineItem` | `po_line_id` (PK), `po_id` (FK), `sku`, `description?`, `qty_ordered` (int>0), `unit_cost` (Decimal), `qty_received` (int, maintained) | `qty_received` == Σ its receipt lines (invariant-checked) |
| `GoodsReceipt` | `id` (PK), `po_id` (FK), `received_by`, `received_at` | one row per receive call |
| `GoodsReceiptLineItem` **[ext]** | `id` (PK), `goods_receipt_id` (FK), `po_line_id` (FK), `qty_received` (int>0) | the per-line deltas of a receipt |
| `Invoice` | `id` (PK), `vendor_id` (FK), `po_id` (FK), `invoice_number`, `amount` (Decimal>0), `status` (PENDING/MATCHED/APPROVED/PAID) | **unique** `(vendor_id, invoice_number)` (C10) |
| `GLEntry` | `id` (PK), `invoice_id` (FK), `account_code` (FK), `debit` (Decimal), `credit` (Decimal), `posted_at` | immutable once written (C12) |
| `IdempotencyRecord` **[ext]** | `(method, resolved_route, key)` (PK), `body_hash`, stored `status`+`body` | in-memory; process lifetime (C3) |

`qty_received` is denormalized onto `POLineItem` for fast match math but is always the sum of
its `GoodsReceiptLineItem` rows; a test asserts the two agree (EVALS).

### Endpoint surface
The authoritative list is REQUIREMENTS §"Endpoint map". Transport summary:
- **PO:** `POST /purchase-orders` (C6) · `POST /purchase-orders/{id}/submit` (C7) ·
  `POST /purchase-orders/{id}/receive` (C8, requires `Idempotency-Key`) ·
  `GET /purchase-orders/{id}` (C9).
- **Invoice:** `POST /invoices` (C10) · `POST /invoices/{id}/match` (C11) ·
  `POST /invoices/{id}/approve` (C12) · `GET /invoices/{id}`.
- **Reads:** `GET /vendors`, `GET /vendors/{id}`, `GET /skus`, `GET /health` (C5).
- **Stretch:** `GET /vendors/{id}/exposure` (S1) · credit-limit background flag (S2) ·
  `POST /agent/execute` (S3).

### Response shape & envelope (C1)
- Success: `{ "data": <resource | {"items":[...]}>, "meta": {...}, "error": null }`.
- Failure: `{ "data": null, "meta": {...}, "error": { "code", "message", "hint", "details" } }`.
- Collections: `data.items` (never bare array/null); vendors ordered by `id`, SKUs by `sku`.
- `meta` carries: `trace_id` (**always present**, per C1/C14); plus **at most one** optional
  status flag — `noop` (natural transition no-op), `idempotent_replay` (key replay), or
  `parsed_intent` (S3). `trace_id` co-occurs with whichever optional flag (if any) is set;
  the three optional flags are mutually exclusive with each other.

### Error model (Appendix A)
A single `AppError(code, *, details=None)` exception. `domain/errors.py` maps each code to its
HTTP status, default message, and hint (the Appendix A table is the source of truth). One
FastAPI exception handler converts any `AppError` into the failure envelope, attaching the
request's `trace_id`. Pydantic validation errors map to `400`. HTTP-status discipline: 400
malformed, 404 not found, 409 state/idempotency conflict, 422 business-rule rejection, 500
unexpected. **The `code` is the contract; status is a coarse hint.**

### State machines (`domain/state_machine.py`)
- **PO:** `DRAFT → SUBMITTED → RECEIVED → CLOSED`. No `PARTIAL`; partial receipts tracked
  per line (C8/C9). `CLOSED` set atomically on invoice approval (C12).
- **Invoice:** `PENDING → MATCHED → APPROVED → (PAID, out of scope)`.
- A single `assert_transition(entity, target)` guard rejects illegal moves with
  `INVALID_STATE_TRANSITION` (carrying `current_status`); approve's non-MATCHED rejection is
  the one exception, expressed as `INVOICE_NOT_MATCHED` (C13 #7).

### Idempotency (`domain/idempotency.py`, C3)
- Identity tuple `(method, resolved route incl. path id, key)`. Required on `receive`,
  optional-but-honored on the two POST creates.
- On a key hit with an equal (canonicalized) body → replay the stored response **before** any
  state validation, tag `meta.idempotent_replay`. Differing body → `409 IDEMPOTENCY_KEY_REUSED`.
- Body equality compares only consumed fields, key-order- and number-format-independent.

### Money (`domain/money.py`, C2)
Parse input to `Decimal` (reject >2dp), compute with `Decimal`, quantize derived totals with
`ROUND_HALF_UP` to 2dp, render as a quoted 2-dp string at the boundary. No float ever appears.

### Persistence & transactions
One SQLAlchemy session per request. Service methods that touch multiple rows wrap the work in
a single transaction so the operation is atomic: **approve** (invoice status + 2 GL entries +
PO close, C12) and **multi-line receive** (all lines or none, C8). On any `AppError`, the
transaction rolls back → no partial writes (the property GUARDRAILS/EVALS assert).

### Observability (`observability.py`, C14)
ASGI middleware: read inbound `X-Trace-Id`, accept only if it matches
`^[A-Za-z0-9._-]{1,128}$` else generate one; stash on request state; emit a one-line
structured log (`trace_id`, method, path, result code/status, key ids); echo the validated
id in `meta` and the `X-Trace-Id` response header. The raw inbound value is never logged or
echoed (injection guard).

### Requirements coverage (every requirement placed)
C1 envelope · C2 money · C3 idempotency · C4 seed · C5 health · C6–C9 PO services · C10–C11
invoice services · C12 GL service · C13 state_machine + service guards · C14 observability ·
S1 exposure_service · S2 credit_service · S3 agent_service. Brief's six entities all modeled
(additions flagged). No requirement is unaddressed.
