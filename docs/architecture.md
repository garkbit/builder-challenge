# Architecture — Purchase-to-Pay (P2P) API

Status: draft for review · Pairs with `requirements.md`, `guardrails.md`, `eval.md`

This document describes **how** the system is structured. The guiding constraint from
`CLAUDE.md`: business logic is kept **separate** from the transport/HTTP layer, boundaries are
typed, and the interface is built for a **machine consumer**.

---

## 1. Stack

- **Python 3.12** (project `.venv`).
- **FastAPI** + **Uvicorn** — typed request/response, automatic OpenAPI (a real bonus: the
  OpenAPI schema *is* the tool manifest an agent/LangGraph can consume).
- **SQLAlchemy 2.0** (typed ORM) over **SQLite** (file or in-memory). No infra.
- **Pydantic v2** — boundary models (DTOs), validation, money coercion.
- **pytest** + **httpx** (async test client) + **hypothesis** (property-based money/state tests).

Why this stack: the brief blesses Python/FastAPI + SQLite; OpenAPI gives us the agent tool
manifest for free; SQLAlchemy lets us enforce invariants and run everything in a transaction.

---

## 2. Layering (strict separation)

```
app/
  main.py            # FastAPI app factory, router wiring, startup seed, exception handlers
  api/               # TRANSPORT ONLY — routers, request/response DTOs, dependency wiring
    purchase_orders.py
    invoices.py
    vendors.py
    agent.py         # stretch S3
  services/          # BUSINESS LOGIC — pure-ish, transport-agnostic, returns domain results
    po_service.py
    invoice_service.py   # 3-way match, approve/GL, exposure
    gl_service.py        # GL entry construction + balance assertion
    matching.py          # the match rule, isolated and unit-testable
  domain/            # ENTITIES + VALUE OBJECTS + ENUMS + state-machine rules
    models.py        # SQLAlchemy ORM models
    enums.py         # POStatus, InvoiceStatus, PaymentTerms, VendorCategory
    money.py         # Money/Decimal helpers, quantize, rounding policy
    errors.py        # DomainError hierarchy -> machine codes (single source of truth)
    accounts.py      # chart of accounts + category->expense-account mapping
  infra/             # PERSISTENCE + CROSS-CUTTING
    db.py            # engine, session, transaction helper
    seed.py          # startup seed data
    idempotency.py   # idempotency key store + replay
    logging.py       # structured logging + request/trace ids
  schemas/           # Pydantic DTOs (typed contracts at the edge)
    common.py        # Envelope, ErrorBody, Meta
    po.py, invoice.py, vendor.py
docs/                # these documents
tests/
```

**Rule of thumb:** a router does parse → call one service method → wrap result in the envelope.
No business rule lives in `api/`. No `Request`/`Response`/HTTP status lives in `services/`.
Services raise `DomainError` subclasses; a single FastAPI exception handler maps them to the
envelope + HTTP status. This keeps the same logic reusable by the agent wrapper (S3) and tests
without going through HTTP.

---

## 3. Data model & persistence

- ORM models mirror `requirements.md` §2. Relationships: `PurchaseOrder 1—* POLineItem`,
  `PurchaseOrder 1—* GoodsReceipt 1—* GoodsReceiptLine`, `Invoice *—1 PurchaseOrder`,
  `Invoice 1—* GLEntry`, `Vendor 1—* PurchaseOrder/Invoice`.
- **Money columns** stored as `Numeric`/Decimal (SQLite affinity handled via a `TypeDecorator`
  that serialises Decimal as a fixed-scale string to avoid float drift). Helper in `money.py`.
- `qty_received` on `POLineItem` is a **derived running total** maintained transactionally when
  a receipt posts — never trusted from the caller.
- **All mutations run inside one DB transaction** per request; on any `DomainError` the
  transaction rolls back so we never half-apply a receipt/match/approval.
- IDs: string UUIDs (opaque, stable) or prefixed ids (`po_…`, `inv_…`) for readability in
  agent traces. Decision recorded at build time.

---

## 4. Response envelope (the agent contract)

Every endpoint — success or failure — returns the same top-level shape:

```jsonc
{
  "ok": true,
  "data": { /* resource or result, or null on error */ },
  "error": null,                       // or ErrorBody (below) when ok=false
  "meta": {
    "request_id": "req_…",            // per-request, also in logs
    "trace_id": "wf_…",               // optional client-supplied workflow correlation
    "idempotent_replay": false         // true when a cached idempotent result was returned
  }
}
```

`ErrorBody`:
```jsonc
{
  "code": "PARTIAL_RECEIPT_PENDING",   // stable machine-readable enum (see guardrails §4)
  "message": "PO po_123 is not fully received; 30 of 50 units outstanding.",
  "hint": "Call POST /purchase-orders/po_123/receive for the outstanding lines, then retry match.",
  "details": { "po_id": "po_123", "outstanding": [ { "sku": "SKU-9234", "outstanding": 30 } ] },
  "retriable": false                    // whether retrying the same call unchanged could succeed
}
```

Design intent: an agent can branch on `error.code`, recover using `error.hint` +
`error.details`, and knows from `retriable` whether to retry or change inputs. `message` is for
humans reading logs; agents key off `code`.

---

## 5. Error model

- One exception base, `DomainError`, with subclasses carrying `code`, default `message`
  template, `http_status`, and `retriable`. Catalogue is the single source of truth, shared by
  docs, code, and tests (see `guardrails.md` §4).
- HTTP status mapping: validation/business-rule rejections → `409`/`422`/`404` as appropriate;
  never `500` for an expected business rejection. `500` is reserved for genuine bugs and always
  carries a generic `INTERNAL` code (no leakage of internals).
- Pydantic validation errors are caught and re-shaped into the same envelope with
  `code = VALIDATION_ERROR` and field-level `details` — so the agent never sees FastAPI's raw
  422 shape.

---

## 6. Idempotency

- All POST mutations accept an optional `Idempotency-Key` header.
- `infra/idempotency.py` stores `(key) -> (status, response_body)` keyed per logical operation.
  A replay with the same key returns the **stored** response with `meta.idempotent_replay=true`
  and performs **no** new side effect.
- A same-key request with a **different body** → `IDEMPOTENCY_KEY_CONFLICT` (prevents an agent
  accidentally reusing a key for a different action).
- Natural idempotency guards reinforce this: duplicate `invoice_number` per vendor is rejected
  regardless of key; state-machine guards make re-submit/re-approve no-op-or-reject.

---

## 7. Observability (agent trace)

- Structured JSON logs via `infra/logging.py`. Every request logs: `request_id`, optional
  `trace_id` (workflow correlation the agent passes across calls), method, path, resolved
  `code`, latency, and key domain ids (`po_id`, `invoice_id`, `vendor_id`).
- Each state transition and GL posting emits an event log line, so a full P2P run
  (create → submit → receive → invoice → match → approve) is reconstructable by filtering on
  `trace_id`. This directly answers the brief's observability conversation starter.
- `GET /healthz` and a lightweight `GET /` describing the service round out operability.

---

## 8. Money handling

- `domain/money.py` centralises: parse → `Decimal`, `quantize(Decimal("0.01"))`, explicit
  rounding policy (`ROUND_HALF_EVEN`), and a guard that rejects more than 2dp at the boundary
  (so an agent passing `12.999` gets `VALIDATION_ERROR`, not silent truncation).
- `received_value` and GL sums are computed in Decimal and asserted balanced before commit.

---

## 9. Agent enablement (maps to brief's conversation starters)

- **Tool exposure**: FastAPI's OpenAPI schema is the tool manifest; each route's docstring +
  typed models become the tool description/args. A thin adapter can register these as LangGraph
  tools. Stretch S3 (`/agent/execute`) demonstrates self-driving the API.
- **Recovery encoding**: the envelope's `code`/`hint`/`details`/`retriable` *is* the contract
  for "what should the agent do next" (e.g. partial-match → receive then retry).
- **Tracing**: §7 `trace_id` correlation.

---

## 10. Build/run

- `uvicorn app.main:app --reload`; SQLite seeded on startup. One-line run in `README`.
- Config via env (`DATABASE_URL`, `SEED=1`) with safe local defaults.
- `pytest -q` runs the suite (`eval.md`).
