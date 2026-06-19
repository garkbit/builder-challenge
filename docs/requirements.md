# Requirements — Purchase-to-Pay (P2P) API

Status: draft for review · Owner: strike team · Source: `interview_challenge_dev.md`

This document captures **what** we are building and the rules it must obey. The **how** lives
in `architecture.md`; the **invariants and red-team cases** live in `guardrails.md`; the
**tests that prove it** live in `eval.md`.

---

## 1. Goal & primary consumer

Stand up a clean, modern **Purchase-to-Pay REST API** for a building-materials distributor.
The **primary consumer is an AI agent**, not a human. Every design choice favours machine
use: consistent response shapes, machine-readable error codes, explicit next-action recovery
hints, typed contracts, and idempotent mutations.

"P2P" (Purchase-to-Pay) is the procurement lifecycle: order goods → receive goods → get
invoiced → match the three documents → approve → post to the general ledger → pay.

---

## 2. Domain entities

All money fields are **`Decimal`, rendered to exactly 2 decimal places** (never float).
Quantities are non-negative integers. IDs are server-generated, opaque, and stable.

| Entity | Fields | Notes |
|---|---|---|
| `Vendor` | id, name, payment_terms (`NET30`/`NET60`), category, is_active, credit_limit? | `category` drives which Expense account is credited. `credit_limit` is nullable (stretch). |
| `PurchaseOrder` | id, vendor_id, status (`DRAFT`/`SUBMITTED`/`RECEIVED`/`CLOSED`), created_at | Header. Holds line items. |
| `POLineItem` | id, po_id, sku, description, qty_ordered, qty_received, unit_cost | `qty_received` is a running total updated by receipts. `unit_cost` is Decimal. |
| `GoodsReceipt` | id, po_id, received_by, received_at, lines[] | One receipt event; lines reference a `POLineItem` + the qty received *in this event*. |
| `Invoice` | id, vendor_id, po_id, invoice_number, amount, status (`PENDING`/`MATCHED`/`APPROVED`/`PAID`) | Single `amount` (no tax/freight split — decision 1.4). `invoice_number` unique per vendor. |
| `GLEntry` | id, invoice_id, account_code, debit, credit, posted_at | Double-entry rows. Exactly one of debit/credit is non-zero per row. |

**Domain decisions locked (see `SCRATCH.md` §1):**
- **1.1 GL direction** — Standard double-entry: **Debit Expense, Credit AP Control**. (Brief's
  literal "Debit AP / Credit Expense" is inverted; we implement the accounting-correct posting
  and document the divergence.)
- **1.2 Partial receipt at match** — **Block**: match is rejected until the PO is fully received.
- **1.3 Tolerance** — **Strict**: reject if invoice amount exceeds received goods value at all.
- **1.4 Tax/freight** — **Single `amount`** field only.

---

## 3. State machines

### 3.1 PurchaseOrder
```
DRAFT --submit--> SUBMITTED --receive(full)--> RECEIVED --(all invoices paid)--> CLOSED
                     ^   |
                     |   +--receive(partial)--> SUBMITTED   (stays open, qty_received grows)
```
- `DRAFT`: created, editable in spirit (we do not expose edit endpoints in core scope).
- `SUBMITTED`: released for fulfilment; receipts allowed.
- `RECEIVED`: every line has `qty_received == qty_ordered`.
- `CLOSED`: terminal; reached when the PO is fully received **and** all its invoices are `PAID`.
  (Auto-transition; no manual close endpoint in core scope.)
- **Illegal transitions** (e.g. receive on a `DRAFT`, submit a `RECEIVED`) → `INVALID_STATE`.

### 3.2 Invoice
```
PENDING --match--> MATCHED --approve--> APPROVED --pay--> PAID
```
- `PENDING`: created, linked to a PO + vendor.
- `MATCHED`: passed the 3-way match.
- `APPROVED`: GL entries generated (balanced). Now a real AP liability.
- `PAID`: settled; removed from outstanding AP exposure.
- A `match` failure leaves the invoice in `PENDING` and returns a typed error (it is not a
  state change).

---

## 4. Functional requirements — core (must ship)

Each endpoint returns the **standard envelope** (`architecture.md` §4) and documents its error
codes. "Idempotent" mutations accept an `Idempotency-Key` header.

### 4.1 PO lifecycle
| # | Endpoint | Behaviour | Key validations |
|---|---|---|---|
| F1 | `POST /purchase-orders` | Create a `DRAFT` PO against a vendor with ≥1 line item. | Vendor exists & **active** (`VENDOR_INACTIVE`); ≥1 line; qty_ordered ≥ 1; unit_cost ≥ 0; valid SKU shape. |
| F2 | `POST /purchase-orders/{id}/submit` | `DRAFT → SUBMITTED`. | PO exists; is `DRAFT` else `INVALID_STATE`. |
| F3 | `POST /purchase-orders/{id}/receive` | Record a `GoodsReceipt`; supports **partial** receipt; updates `qty_received`; flips PO to `RECEIVED` when fully received. | PO is `SUBMITTED`/partially received; each line qty ≥ 1; **cumulative received ≤ ordered** (`RECEIVE_EXCEEDS_ORDERED`); referenced line belongs to PO. |
| F4 | `GET /purchase-orders/{id}` | Full PO detail **including per-line receipt status** (ordered, received, outstanding) and a roll-up status. | PO exists. |

### 4.2 Invoice matching
| # | Endpoint | Behaviour | Key validations |
|---|---|---|---|
| F5 | `POST /invoices` | Create a `PENDING` invoice linked to a PO. | PO exists; vendor matches PO's vendor (`VENDOR_MISMATCH`); `invoice_number` unique per vendor (`DUPLICATE_INVOICE_NUMBER`); amount ≥ 0.01. |
| F6 | `POST /invoices/{id}/match` | **3-way match**: invoice vs PO vs goods receipt. On success `PENDING → MATCHED`. | **Reject if `amount > received_value`** (`MATCH_AMOUNT_EXCEEDS_RECEIVED`); **block if PO not fully received** (`PARTIAL_RECEIPT_PENDING`); invoice must be `PENDING`. |

**3-way match definition.** `received_value = Σ(line.qty_received × line.unit_cost)` over the
PO. Match passes iff: PO is fully received (decision 1.2) **and** `invoice.amount ≤ received_value`
(strict, decision 1.3). The response echoes `received_value`, `invoice_amount`, and `variance`
so the agent can reason about the gap.

### 4.3 GL posting
| # | Endpoint | Behaviour | Key validations |
|---|---|---|---|
| F7 | `POST /invoices/{id}/approve` | Approve a `MATCHED` invoice and **auto-generate balanced GL entries**. `MATCHED → APPROVED`. | Invoice must be `MATCHED` else `INVOICE_NOT_MATCHED`. |

**GL posting rule (decision 1.1).** Generate exactly two entries for `invoice.amount`:
- **Debit** Expense account (resolved from `vendor.category`) — the cost is incurred.
- **Credit** `AP Control` (`2000`) — the liability we now owe.
- Invariant: `Σ debit == Σ credit == invoice.amount`. Asserted in code and in tests.

### 4.4 Validation throughout (cross-cutting)
- V1 Inactive vendors cannot have new POs.
- V2 Cannot receive more qty than ordered (cumulative).
- V3 Cannot approve an unmatched invoice.
- V4 Cannot match across mismatched vendor/PO.
- V5 All money is Decimal, 2dp on the wire; reject malformed/over-precision money at the boundary.

---

## 5. Functional requirements — stretch (if time allows)

| # | Endpoint | Behaviour |
|---|---|---|
| S1 | `GET /vendors/{id}/exposure` | Total outstanding AP liability = Σ `amount` of invoices in `APPROVED` (booked, not yet `PAID`). Returns breakdown + total. |
| S2 | `POST /invoices/{id}/pay` | `APPROVED → PAID`; optional second GL pair (Dr AP / Cr Cash) — documented, low priority. Needed to make exposure move. |
| S3 | Agent wrapper | `POST /agent/execute` — parse a NL instruction (e.g. *"Create a PO for 50 units of SKU-9234 from vendor ACME at $12.50/unit"*) and execute via our own API. Deterministic parser first; LLM optional. |
| S4 | Async credit-limit flag | Background task flags invoices where the vendor's total open AP exceeds `credit_limit`. |

---

## 6. Non-functional requirements

- **Agent-first contract**: every response uses one envelope; every failure carries a stable
  `code`, a human `message`, and an actionable `hint`. (Detail in `architecture.md` §4–5.)
- **Idempotency**: all POST mutations accept `Idempotency-Key`; replay returns the original
  result, never a duplicate side effect.
- **Determinism**: given the same seed + same calls, identical output (no wall-clock in logic
  paths beyond timestamps; timestamps injectable for tests).
- **Money correctness**: `Decimal` end-to-end; quantize to 2dp; banker's-rounding policy
  documented; no float anywhere in money math.
- **Observability**: structured logs with a `request_id` and a `workflow`/`trace` correlation
  so an agent's full P2P run can be reconstructed (see `architecture.md` §7).
- **Runs locally in one line**: SQLite, seeded on startup (2–3 vendors, 5–10 SKUs). `README`
  with a single run command.
- **Typed boundaries**: Pydantic request/response models; no untyped dicts at the edge.

---

## 7. Seed data (startup)

- **Vendors**: ACME Building Supply (`NET30`, category `MATERIALS`, active), Northwind Lumber
  (`NET60`, category `LUMBER`, active), Cement Co (`NET30`, category `MATERIALS`, **inactive** —
  so the V1 rejection path is demoable immediately). Credit limits set for S4.
- **SKUs**: 5–10 building-materials SKUs (e.g. `SKU-1001` 2x4 stud, `SKU-1002` drywall sheet,
  `SKU-9234` cement bag, …) with reference unit costs.
- **Chart of accounts**: `2000` AP Control; Expense accounts per category (`5010` Materials,
  `5020` Lumber, `5090` Uncategorised fallback).

---

## 8. Out of scope (this build)

Auth/multi-tenant, real payment rails, currency/FX, tax & freight decomposition, PO editing
endpoints, vendor CRUD beyond seed, tolerance bands, GR/IR clearing accounts, pagination at
scale. Noted as future extensions where relevant.

---

## 9. Acceptance criteria (traceable)

Build is "done for core" when every row in §4 has: a passing happy-path test, at least one
adversarial test from `guardrails.md`, and a documented manual verification (curl) in the
`README`. Stretch items §5 are individually optional and each ships with its own test. Full
mapping in `eval.md`.
