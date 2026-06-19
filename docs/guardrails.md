# Guardrails — Purchase-to-Pay (P2P) API

Status: draft for review · Pairs with `requirements.md`, `architecture.md`, `eval.md`

This is the **red-team and invariants** document. Per `CLAUDE.md`: enforce invariants in code
(don't trust callers), validate at the boundary, and treat every step adversarially — "what
would a malicious caller or a buggy agent do here?" Every item below should be **enforced in
code and pinned by a test** (cross-referenced in `eval.md`).

---

## 1. Core invariants (must always hold)

| # | Invariant | Enforced where |
|---|---|---|
| I1 | **Money is Decimal, 2dp.** No float in any money path; >2dp input rejected at boundary. | `domain/money.py`, DTO validators |
| I2 | **GL always balances:** `Σ debit == Σ credit == invoice.amount` for each approval. | `services/gl_service.py`, asserted pre-commit |
| I3 | **Cumulative received ≤ ordered** for every line, always. | `services/po_service.py` receipt path |
| I4 | **No overpayment:** an invoice can never be matched/approved for more than received goods value. | `services/matching.py` |
| I5 | **State transitions are legal-only;** illegal transitions reject, never mutate. | state guards in services |
| I6 | **Mutations are atomic:** a request either fully applies or rolls back — no partial receipt/match/post. | per-request transaction |
| I7 | **Idempotent replays cause no second side effect.** | `infra/idempotency.py` |
| I8 | **Inactive vendor ⇒ no new PO.** | F1 validation |
| I9 | **Invoice ↔ PO ↔ vendor coherence:** an invoice's vendor must equal its PO's vendor. | F5 validation |
| I10 | **Derived fields are server-owned:** `qty_received`, statuses, GL entries are never taken from the caller. | services |

---

## 2. Adversarial / edge cases to defend (red-team backlog)

Each becomes at least one test. Grouped by workflow.

### 2.1 PO creation (F1)
- Empty `line_items` → reject (`VALIDATION_ERROR`, "≥1 line required").
- `qty_ordered` = 0 or negative; `unit_cost` negative; non-numeric; >2dp cost → reject.
- Unknown `vendor_id` → `VENDOR_NOT_FOUND`. Inactive vendor → `VENDOR_INACTIVE`.
- Duplicate SKU lines in one PO → decide: allow (two lines) but never merge silently; document.
- Huge qty / huge cost (overflow, e.g. `9.99e9`) → bounded + Decimal-safe, no float overflow.
- Unicode/very long `description`, injection-y strings → stored as data, never interpolated.
- Missing/empty SKU, malformed SKU shape → reject.

### 2.2 Submit (F2)
- Submit a non-existent PO → `PO_NOT_FOUND`.
- Submit a PO already `SUBMITTED`/`RECEIVED`/`CLOSED` → `INVALID_STATE` (idempotent-friendly
  message). Re-submit with same `Idempotency-Key` → replay, not error.
- Submit a `DRAFT` with zero line items (shouldn't exist, but assert).

### 2.3 Receive (F3) — highest-risk area
- Receive more than ordered in one shot → `RECEIVE_EXCEEDS_ORDERED`.
- **Receive that crosses the line cumulatively** (e.g. 30 then 30 on a 50-qty line) →
  rejected at the second receipt; this is the classic off-by-one money leak. Pin it.
- Receive against a `DRAFT` (not yet submitted) → `INVALID_STATE`.
- Receive a line that **belongs to a different PO** → reject (`LINE_NOT_IN_PO`).
- Receive qty 0 or negative → reject.
- Partial receipts summing exactly to ordered → PO flips to `RECEIVED` precisely at equality.
- Concurrent/duplicate receipt with same `Idempotency-Key` → applied once.
- Receipt referencing unknown line id → reject.

### 2.4 Invoice create (F5)
- Duplicate `invoice_number` for same vendor → `DUPLICATE_INVOICE_NUMBER` (prevents
  double-billing). Same number, *different* vendor → allowed.
- Invoice vendor ≠ PO vendor → `VENDOR_MISMATCH`.
- Invoice against non-existent PO → `PO_NOT_FOUND`.
- `amount` ≤ 0, >2dp, non-numeric → reject.
- Invoice against a `DRAFT`/unsubmitted PO → decision: allow create (PENDING) but it will fail
  match until received; document so the agent isn't surprised.

### 2.5 Match (F6) — financial heart
- Invoice amount **> received value** → `MATCH_AMOUNT_EXCEEDS_RECEIVED` (strict, no tolerance).
- **Partial receipt pending** (any open qty) → `PARTIAL_RECEIPT_PENDING` (block — decision 1.2).
- Invoice amount **= received value exactly** → passes (boundary).
- Invoice amount **< received value** (under-billing) → passes; record positive variance.
- Match an invoice not in `PENDING` (already MATCHED/APPROVED/PAID) → `INVOICE_NOT_MATCHABLE`.
- Match when **nothing received yet** (received_value = 0) → `PARTIAL_RECEIPT_PENDING`
  (or `NOTHING_RECEIVED`), never a 0-value pass.
- Float-vs-Decimal trap: `0.1 + 0.2` style sums must equal expected to the cent.
- Mismatched units: received_value uses the **PO unit_cost**, not any cost the invoice claims —
  the invoice only asserts a total `amount`. Pin that the PO is the source of price truth.

### 2.6 Approve / GL (F7)
- Approve an unmatched invoice (`PENDING`) → `INVOICE_NOT_MATCHED`.
- Approve an already-`APPROVED`/`PAID` invoice → `INVALID_STATE`; no duplicate GL entries.
- GL entries must sum-balance to the cent; assert and test with awkward amounts
  (e.g. `0.01`, `999999.99`, repeating-decimal-prone splits).
- Expense account resolves from vendor category; **unknown category → fallback `5090`**, never
  crash, and log a warning.
- Re-approve with same `Idempotency-Key` → replay, single GL set.

### 2.7 Exposure / pay (S1/S2)
- Exposure counts only `APPROVED`-not-`PAID`; paying an invoice must reduce exposure.
- Exposure for unknown vendor → `VENDOR_NOT_FOUND`.
- Exposure with no invoices → `0.00`, not null/empty.

### 2.8 Cross-cutting
- `Idempotency-Key` reused with a **different body** → `IDEMPOTENCY_KEY_CONFLICT`.
- Malformed JSON / wrong content-type → clean `VALIDATION_ERROR`, never a stack trace.
- Unknown route / method → consistent envelope, not FastAPI default HTML.
- Every expected rejection is a 4xx with a `code`; only true bugs are 5xx `INTERNAL`.

---

## 3. Security & safety posture

- **No secrets, no auth bypass surface** (auth is out of scope, but we don't fake it insecurely).
- **Input is data, never code:** all strings parameterised via the ORM; no string-built SQL; no
  `eval` on agent input. The stretch agent wrapper (S3) parses into **validated typed calls**,
  never executes arbitrary code.
- **No internal leakage:** 5xx returns a generic `INTERNAL` code; stack traces only to logs.
- **Resource bounds:** cap line-items-per-PO and request size to avoid pathological payloads.
- **Determinism for audit:** timestamps are the only nondeterminism and are injectable in tests.

---

## 4. Error code catalogue (single source of truth)

Codes are stable strings; `services/` raise the matching `DomainError`. Agents branch on these.

| Code | HTTP | Retriable | Meaning / typical hint |
|---|---|---|---|
| `VALIDATION_ERROR` | 422 | no | Malformed/invalid field; `details` lists fields. |
| `NOT_FOUND` | 404 | no | Unknown route or resource (generic routing 404). |
| `METHOD_NOT_ALLOWED` | 405 | no | HTTP method not allowed on this route. |
| `VENDOR_NOT_FOUND` | 404 | no | Unknown vendor id. |
| `VENDOR_INACTIVE` | 409 | no | Vendor inactive; cannot create PO. |
| `PO_NOT_FOUND` | 404 | no | Unknown PO id. |
| `INVOICE_NOT_FOUND` | 404 | no | Unknown invoice id. |
| `INVALID_STATE` | 409 | no | Operation not allowed from current status; hint names allowed status. |
| `RECEIVE_EXCEEDS_ORDERED` | 409 | no | Cumulative receive would exceed ordered; hint gives outstanding qty. |
| `LINE_NOT_IN_PO` | 422 | no | Receipt references a line not on this PO. |
| `DUPLICATE_INVOICE_NUMBER` | 409 | no | Invoice number already used for this vendor. |
| `VENDOR_MISMATCH` | 409 | no | Invoice vendor ≠ PO vendor. |
| `PARTIAL_RECEIPT_PENDING` | 409 | yes* | PO not fully received; finish receiving then retry. (*retriable after receiving) |
| `MATCH_AMOUNT_EXCEEDS_RECEIVED` | 409 | no | Invoice > received value; hint gives received_value + variance. |
| `INVOICE_NOT_MATCHABLE` | 409 | no | Invoice not in PENDING. |
| `INVOICE_NOT_MATCHED` | 409 | no | Approve attempted before match. |
| `IDEMPOTENCY_KEY_CONFLICT` | 409 | no | Key reused with a different body. |
| `INTERNAL` | 500 | maybe | Unexpected error; details suppressed. |

This table is mirrored in code (`domain/errors.py`) and asserted complete by a test that walks
the enum (no code drift between docs and implementation).

---

## 5. Definition of "reviewed" for a slice

Before moving on from any slice: happy path works (test + manual curl), the relevant §2 rows
have tests, the §1 invariants it touches are asserted, and the error codes it can emit exist in
§4. Only then commit.
