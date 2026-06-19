# Purchase-to-Pay (P2P) API — Requirements

Source of truth for the build. Derived from `interview_challenge_dev.md` (the brief) and
`SCRATCH.md` (clarifying questions answered on the call), under the conventions in
`CLAUDE.md`.

This API is built **agent-first**: the primary caller is an AI agent, not a human. Every
choice below favors a predictable, machine-readable contract.

> **Revision note:** this version incorporates a 6-lens adversarial review (financial,
> state-machine, agent-API, brief-fidelity, testability, scope). Spots where the review
> changed a decision are marked `[RR]`.

---

## 0. Conventions used in this document

- **Domain terms, in plain words** (CLAUDE.md asks us to explain these for a junior reader):
  - **AP (Accounts Payable):** money we owe vendors for goods/services we've received but
    not yet paid. It is a *liability*.
  - **GL (General Ledger):** the company's master list of accounting entries. Every entry
    is a **debit** to one account and a **credit** to another; the two must be equal so the
    books stay balanced (this is "double-entry" accounting).
  - **3-way match:** before paying a vendor's invoice, check it against three documents —
    the **Purchase Order** (what we agreed to buy), the **Goods Receipt** (what actually
    arrived), and the **Invoice** (what the vendor is billing). If all three agree, it is
    safe to pay. This is the core control that stops overpayment.
  - **GAAP-compliant posting:** when we approve a bill we *incur an expense and a
    liability*. In standard accounting that means **debit the Expense account** (expenses
    increase with debits) and **credit AP Control** (liabilities increase with credits).
    > ⚠️ **Deviation from the brief, by decision (SCRATCH 1.1).** The brief specifies
    > *Debit `AP Control` account, Credit `Expense` account (based on vendor category)*.
    > Decision **1.1** chose GAAP-compliant, which is the **reverse**. We implement GAAP:
    > **Debit Expense, Credit AP Control** — keeping the brief's "expense account chosen by
    > vendor category" mechanism.
    > **Why the brief's literal direction is backwards (for the junior reader):** debiting
    > AP Control when we approve a bill would *reduce* what we owe at the very moment we
    > take on the obligation — that's nonsensical. Approving a bill should *increase* the
    > liability, so GAAP credits AP Control and debits Expense.
- **Schema extensions beyond the brief `[RR]`:** the brief's `Vendor` entity is
  `(id, name, payment_terms, is_active)` but its GL rule needs a vendor *category*, so we
  add **`Vendor.category`** (`MATERIALS`/`SERVICES`). Stretch **S2** additionally adds
  **`Vendor.credit_limit`**. These additions are intentional, flagged here for the same
  reason we flag the GL-direction deviation.
- **Requirement IDs** are stable (`C#` = Core, `S#` = Stretch). Acceptance criteria are
  labeled **AUTO** (automated test) and **MAN** (manual check, e.g. curl).
- **Assumed stack:** Python + FastAPI + SQLAlchemy + SQLite, served at
  `http://localhost:8000`. Manual `curl` examples assume this. (Flagged as an assumption,
  see §Open Questions — any equivalent stack satisfies these requirements.)
- **Error codes** are the contract. The full enumeration lives in **Appendix A**; that
  table is authoritative.

### Core scope `[RR]` (decided: all Core is must-ship)

The brief budgets **60 min for Core** and says *"tests are a bonus."* **By the builder's
decision we deliberately raise the bar above that:** every Core requirement (C1–C14) is
**must-ship**, including `Idempotency-Key` replay (C3), observability (C14), and the
**AUTO** test suites — not just the MAN curl checks. This is a conscious choice to favor
agent-safety and correctness over the brief's lighter test expectation. If the live clock
forces a cut, that is a real-time conversation, not a pre-planned descope.

Stretch items (S1–S3) are ordered by **ascending ambition** (easiest win first) and are
genuinely optional — built only if time allows.

---

## Endpoint map (target surface)

| # | Method & path | Purpose | Group |
|---|---|---|---|
| C6 | `POST /purchase-orders` | Create draft PO with line items | PO lifecycle |
| C7 | `POST /purchase-orders/{id}/submit` | Submit a draft PO | PO lifecycle |
| C8 | `POST /purchase-orders/{id}/receive` | Record a (partial) goods receipt | PO lifecycle |
| C9 | `GET /purchase-orders/{id}` | Full PO detail incl. per-line receipt status | PO lifecycle |
| C10 | `POST /invoices` | Create an invoice linked to a PO | Invoice matching |
| C11 | `POST /invoices/{id}/match` | 3-way match | Invoice matching |
| C12 | `POST /invoices/{id}/approve` | Approve matched invoice, post GL | GL posting |
| C5 | `GET /health` | Liveness probe | Foundations |
| S1 | `GET /vendors/{id}/exposure` | Outstanding AP liability for a vendor | Stretch |
| S2 | (background) credit-limit flagging | Flag vendors whose open AP breaches credit limit | Stretch |
| S3 | `POST /agent/execute` | Natural-language instruction → execute via the API | Stretch |

Supporting reads (cheap, agent convenience): `GET /vendors`, `GET /vendors/{id}`,
`GET /invoices/{id}`, `GET /skus`. They follow the same envelope (C1), including the
list shape for the collection endpoints.

---

# CORE (must ship)

## Foundations (cross-cutting — apply to every endpoint)

### C1 — Consistent, machine-readable response & error envelope
**What:** Every response uses one predictable shape so an agent never has to guess.

**Rules:**
- **Success:** HTTP 2xx with body `{ "data": <resource-or-collection>, "meta": {...},
  "error": null }`.
- **Collections `[RR]`:** for GET-list endpoints (`GET /vendors`, `GET /skus`), `data` is an
  object `{ "items": [ ... ] }` — never a bare array, never null. Empty result is
  `{ "items": [] }`. Items come back in a **stable, deterministic order**: vendors by `id`,
  SKUs by `sku` (the natural keys these seeded entities actually have — neither has a
  `created_at`). The dataset is bounded by seed data, so **no pagination in Core** (if a
  dataset later grows unbounded, add `limit`/`offset` — out of scope here, see Non-Goals).
- **Failure:** non-2xx with body `{ "data": null, "meta": {...}, "error": { "code",
  "message", "hint", "details" } }` where:
  - `code` — stable, UPPER_SNAKE machine code (e.g. `VENDOR_INACTIVE`). Never reworded.
    Every code the service can emit is listed in **Appendix A**.
  - `message` — short human explanation.
  - `hint` — the recommended **next action** for the caller (e.g. "Receive the remaining
    quantity before matching."). This is what lets an agent self-recover.
  - `details` — structured specifics (offending fields, ids, expected vs actual amounts).
- **HTTP status discipline:** `400` malformed/validation, `404` not found, `409` illegal
  state transition / idempotency conflict, `422` business-rule rejection, `500`
  unexpected. The `code` is the contract; the status is a coarse hint.
- Every response carries a correlation id (`trace_id`) in `meta` and the `X-Trace-Id`
  header so a full P2P run can be traced (see C14).

**AUTO:**
- A success response validates against the success schema; `error` is `null`.
- A GET-list response has `data.items` as an array (possibly empty) in the stated stable
  order (vendors by `id`, SKUs by `sku`); `error` is null.
- Each defined error path returns the exact `code` and an HTTP status from the table above.
- Every error body contains non-empty `code`, `message`, and `hint`.
- Every code the **built** surface can emit appears in Appendix A; and every **Core** code
  in Appendix A is reachable by some Core path. (Stretch codes must be reachable only when
  their S# item is built — see Appendix A.)
**MAN:**
- `curl -s localhost:8000/purchase-orders/does-not-exist | jq` → `error.code ==
  "PO_NOT_FOUND"`, `data == null`, HTTP 404, and a usable `hint`.

### C2 — Money & numeric correctness
**What:** All monetary values are exact decimals, rendered to 2 dp.

**Rules:**
- Money stored and computed as `Decimal` (never float). **Serialized as a JSON string with
  exactly 2 dp (e.g. `"1250.00"`); never a bare JSON number `[RR]`** (a JSON number cannot
  preserve the trailing-zero precision the contract requires).
- **Rounding mode is ROUND_HALF_UP**, applied only to *computed/derived* totals at the 2-dp
  boundary — never to echo back input. (Note: Python's `Decimal`/`round` default is
  half-*even*; we must override it.)
- Quantities are integers `> 0` (fractional units are out of scope, see Non-Goals).
- `unit_cost` and `amount` are `Decimal > 0`, **max 2 dp on input** (more precision is
  rejected, see C6/C10).
- Line value = `qty * unit_cost`; PO/received/invoice totals are sums of line values.
  No intermediate float ever appears.

**AUTO:**
- Property test: for representative values, `Decimal` arithmetic equals the rendered total;
  no float drift (e.g. `0.1 + 0.2` style errors cannot occur).
- Serialized money always matches `^-?\d+\.\d{2}$` (quoted string).
- **Rounding `[RR]`:** the money-rendering helper renders `0.125 → "0.13"` (HALF_UP) and
  explicitly **not** `"0.12"` (HALF_EVEN); `2.675 → "2.68"`; `-0.005 → "-0.01"` with no
  negative-zero (`"-0.00"`). (Tested directly on the helper, since core arithmetic on
  integer qty × 2-dp cost can't itself produce a sub-cent value.)
**MAN:**
- Create a PO with `unit_cost 12.50, qty 3`; `GET` it → line value renders `"37.50"`.

### C3 — Idempotent mutations `[RR]` (substantially tightened by review)
**What:** Retrying a mutation (network blip, agent re-run) must never double-apply.

**Rules:**
- **State transitions are naturally idempotent:** re-submitting a `SUBMITTED` PO, or
  re-matching a `MATCHED` invoice, returns `200` with the current resource and
  `meta.noop = true` — it does **not** error and does **not** change state again.
- **`Idempotency-Key` header:**
  - **Required on `POST .../receive`** — the one additive, repeatable, double-count-prone
    mutation. A receive request **without** the header → `400 IDEMPOTENCY_KEY_REQUIRED`
    (so an un-keyed retry can never silently double-count `qty_received`).
  - **Optional but honored** on `POST /purchase-orders` and `POST /invoices`.
- **Scope / identity `[RR]`:** an idempotency record is keyed by the tuple **`(method,
  resolved route, key)`**, where *resolved route* includes any path id. So for receive the
  identity is `(POST, /purchase-orders/{the concrete PO id}/receive, key)`. Consequences:
  the same key on two **different endpoints** never collides; and the same key reused across
  **two different POs** is two independent identities (no replay, no `409`). Any future
  path-scoped keyed endpoint inherits this rule.
- **Body equality:** matched on the **canonicalized** request payload — the fields the
  endpoint actually consumes — independent of JSON key order and numeric formatting (so
  `12.5` and `12.50` are equal). The server MUST NOT derive an implicit key by hashing the
  body when no header is present.
- **Replay vs conflict** (within one `(method, resolved route, key)` identity):
  - Same identity + equal body → **replay the original stored response verbatim**
    (original status + body), with `meta.idempotent_replay = true`. This replay happens
    **before** any state-transition validation, so a retried *final* receipt replays its
    original `200` rather than hitting `INVALID_STATE_TRANSITION`.
  - Same identity + different body → `409 IDEMPOTENCY_KEY_REUSED`.
  - `meta.noop` is reserved for natural transition no-ops; `meta.idempotent_replay` marks
    key replays. They are distinct.
- **Retention:** in-memory, process lifetime (single-process dev server; concurrency of
  in-flight duplicates is a Non-Goal).

**AUTO:**
- Submit→submit on one PO: second call `200`, `meta.noop == true`, status still `SUBMITTED`.
- `receive` same body twice with one `Idempotency-Key` → `qty_received` increments once;
  second response carries `meta.idempotent_replay == true`.
- `receive` with **no** key → `400 IDEMPOTENCY_KEY_REQUIRED`, `qty_received` unchanged.
- `receive` same body with **two different** keys → two receipts accumulate (proves the key,
  not the body, is the unit of idempotency).
- Same key value on two different endpoints → no `409`; each processed independently.
- Same key + same body on `receive` against **two different POs** → two independent
  receipts; no `meta.idempotent_replay`, no `409` (the resolved PO id is part of the identity).
- Same key + semantically-equal-but-reformatted body (reordered keys, `12.5` vs `12.50`)
  → replay, not `409`.
- Receive the *final* quantity (PO → `RECEIVED`) with key `k1`, then replay `k1`+same body →
  original `200` (not `409`), `qty_received` unchanged.
**MAN:**
- Run the same `receive` curl twice with `-H "Idempotency-Key: k1"`; `GET` the PO → the
  received quantity reflects a single receipt; second response shows
  `meta.idempotent_replay`.

### C4 — Seed data on startup `[RR]`
**What:** The system is immediately callable with realistic data; every Core+Stretch path is
exercisable from the seed.

**Rules:**
- Seed **4 vendors** (stable ids), covering active/inactive **and** both categories so the
  GL/expense branches are both reachable end-to-end:
  - `v-acme`  — ACME Building Supply — NET30, `MATERIALS`, **active**
  - `v-global` — Global Lumber Co — NET60, `MATERIALS`, active
  - `v-bright` — Brightline Electrical — NET30, `SERVICES`, **active** (exercises 5100)
  - `v-defunct` — Defunct Drywall — NET30, `SERVICES`, **inactive** (exercises `VENDOR_INACTIVE`)
- Seed a **chart of accounts** (stable codes): `2000` AP Control (liability); expense
  accounts `5000` Cost of Materials (`MATERIALS`), `5100` Outside Services (`SERVICES`).
- Seed **5–10 SKUs** with **stable codes** (`sku`, `description`, `default_unit_cost`),
  including at least `SKU-1001`, `SKU-1002`, and `SKU-9234` (referenced by the C6 curl and
  the S3 sample instruction); the rest are filler for a realistic catalog.
- **Deterministic seed values:** every fresh boot produces the same ids/codes; tests assert
  them literally (e.g. vendor `v-acme`, AP Control `2000`). curl examples use these ids.

**AUTO:** After startup, counts match (4 vendors, ≥1 inactive, ≥1 active `SERVICES`,
3 accounts, 5–10 SKUs); seed ids/codes equal the documented constants on every boot.
**MAN:** `curl -s localhost:8000/vendors | jq '.data.items'` shows the four vendors with
the inactive flag and categories.

### C5 — Local runnability & health
**What:** One-line run; a liveness endpoint.

**Rules:** `README.md` documents a single command to install+run. `GET /health` returns
`200 {"data":{"status":"ok"}, "meta":{"trace_id":"..."}, "error":null}` (the full C1
envelope; a static **liveness** check — no dependency probing; an in-memory single-process
app needs nothing more). No external infra (SQLite/in-memory only).

**AUTO:** A test boots the app and asserts `/health` is `200`.
**MAN:** Follow the README's one command from a clean checkout; `curl localhost:8000/health`
→ `200 ok`.

---

## PO Lifecycle

> PO status machine: `DRAFT → SUBMITTED → RECEIVED → CLOSED`. There is **no** `PARTIAL`
> status (not in the brief's enum); partial receipts are tracked **per line item**, and the
> PO stays `SUBMITTED` until every line is fully received, then becomes `RECEIVED`.
> `CLOSED` is set when the PO's invoice is approved (C12). `[RR]` A fully-`RECEIVED` PO whose
> invoice is never created/approved is a legitimate **resting state** (terminal-for-this-run);
> there is no cancel endpoint in Core (see Non-Goals / Open Q4).

### C6 — Create a draft purchase order
**What:** `POST /purchase-orders` creates a `DRAFT` PO against a vendor with ≥1 line item.

**Rules:**
- Request (typed): `vendor_id`, `line_items: [{ sku, description?, qty_ordered, unit_cost }]`.
- Rejections: vendor missing → `404 VENDOR_NOT_FOUND`; vendor inactive →
  `422 VENDOR_INACTIVE`; empty line items → `422 PO_NO_LINE_ITEMS`; `qty_ordered <= 0` →
  `422 INVALID_QUANTITY`; `unit_cost <= 0` **or `unit_cost` with >2 dp** →
  `422 INVALID_UNIT_COST` `[RR]`.
- **Duplicate SKU lines are allowed** (summed independently → two distinct `POLineItem`s).
  Because of this, receiving and detail reporting key on `po_line_id`, not `sku` (see C8/C9).
- Each created line gets a stable `po_line_id`. Response: created PO with `status = DRAFT`,
  each line with `qty_received = 0`, computed line values, and PO total.

**AUTO:**
- Happy path → `201`, `status == DRAFT`, totals correct, all `qty_received == 0`, each line
  has a `po_line_id`.
- Each rejection above returns its exact `code`.
- Adversarial: negative/zero qty, zero/negative unit_cost, **>2dp unit_cost →
  `422 INVALID_UNIT_COST`** `[RR]`, empty `line_items`, unknown vendor, inactive vendor,
  duplicate SKU lines (allowed → two line items with distinct `po_line_id`).
**MAN:**
```
curl -s -X POST localhost:8000/purchase-orders -H 'content-type: application/json' -d '{
  "vendor_id":"v-acme",
  "line_items":[{"sku":"SKU-1001","qty_ordered":100,"unit_cost":10.00},
                {"sku":"SKU-1002","qty_ordered":10,"unit_cost":25.00}]}' | jq
```
→ `201`, total `"1250.00"`. Repeat with `v-defunct` → `422 VENDOR_INACTIVE`.

### C7 — Submit a purchase order
**What:** `POST /purchase-orders/{id}/submit` moves `DRAFT → SUBMITTED`.

**Rules:**
- Only from `DRAFT`. From `SUBMITTED` → idempotent no-op (`meta.noop`). From
  `RECEIVED`/`CLOSED` → `409 INVALID_STATE_TRANSITION` with `details.current_status` and a
  `hint`. Unknown PO → `404 PO_NOT_FOUND`.

**AUTO:** DRAFT→submit `200 SUBMITTED`; submit again `200 noop`; submit a RECEIVED PO `409`.
**MAN:** Submit the PO from C6 → `status SUBMITTED`; submit again → `meta.noop true`.

### C8 — Record a goods receipt (partial supported) `[RR]`
**What:** `POST /purchase-orders/{id}/receive` records what physically arrived; may be
partial and may be called multiple times. **Requires an `Idempotency-Key` header (C3).**

**Rules:**
- Allowed only when PO is `SUBMITTED`. Any other status (`DRAFT`/`RECEIVED`/`CLOSED`) →
  **`409 INVALID_STATE_TRANSITION`** with `details.current_status` and
  `details.required_status: "SUBMITTED"` and a `hint` `[RR]` (single code for all
  not-receivable states, consistent with C13 #7 — the former `PO_NOT_SUBMITTED` is removed).
- Request: `received_by`, `line_items: [{ po_line_id (preferred) | sku, qty_received }]`.
  Creates a `GoodsReceipt` with its own line items; **accumulates** onto each PO line's
  `qty_received`.
- **Line identification `[RR]`:** `po_line_id` is canonical. A line keyed by `sku` is
  accepted only when that SKU maps to **exactly one** line on the PO; if the SKU appears on
  more than one line → `422 AMBIGUOUS_SKU_LINE` (`details` lists candidate `po_line_id`s,
  `hint` = re-send keyed by `po_line_id`). A SKU/`po_line_id` not on the PO →
  `422 LINE_NOT_ON_PO`.
- Invariant (C13): cumulative `qty_received` per line may **never exceed** `qty_ordered` →
  `422 QTY_EXCEEDS_ORDERED` (`details.ordered`, `details.already_received`,
  `details.attempted`). `qty_received <= 0` → `422 INVALID_QUANTITY`.
- **Check precedence `[RR]`:** the per-line checks (`QTY_EXCEEDS_ORDERED`, line identity)
  apply only while the PO is `SUBMITTED`. Once the PO is `RECEIVED`/`CLOSED` it is no longer
  receivable, so **any** further receive returns `409 INVALID_STATE_TRANSITION` (the status
  gate wins — it is *not* re-reported as a qty error). So an over-receipt surfaces as
  `422 QTY_EXCEEDS_ORDERED` only while the PO is still `SUBMITTED` — e.g. pushing one line
  over its ordered qty while another line is still short (so the PO has not flipped to
  `RECEIVED`).
- **Atomic multi-line receipt `[RR]`:** a receipt body is all-or-nothing. If any line is
  invalid (over-receipt, ambiguous, not-on-PO), the **whole** request is rejected — no
  `GoodsReceipt` row is created and no sibling line's `qty_received` is bumped.
- When, after this receipt, **all** lines satisfy `qty_received == qty_ordered`, PO →
  `RECEIVED`. Otherwise it remains `SUBMITTED`.
- Idempotent via the required `Idempotency-Key` (C3) — retries replay, never double-count.

**AUTO:**
- Partial receipt: PO stays `SUBMITTED`; line shows `qty_received` < ordered.
- Two receipts (distinct keys) summing to ordered → PO `RECEIVED`.
- Over-receipt **while the PO is still `SUBMITTED`** (one shot, or cumulatively across calls
  on a multi-line PO where another line is still short) → `422 QTY_EXCEEDS_ORDERED`.
- Receive on DRAFT, or any **fresh (non-replayed)** receive after the PO has reached
  `RECEIVED`/`CLOSED` → `409 INVALID_STATE_TRANSITION` with `required_status: "SUBMITTED"`
  (status gate, per the precedence rule). A same-key **replay** of the final receipt still
  returns its original `200` per C3's replay-before-state-gate rule — not `409`.
- SKU that appears on two lines, keyed by `sku` → `422 AMBIGUOUS_SKU_LINE` with candidates.
- **Mixed multi-line atomicity:** body with one in-bounds line + one over-receipt line →
  `422 QTY_EXCEEDS_ORDERED`; the in-bounds line's `qty_received` is unchanged, no
  `GoodsReceipt`/receipt-lines created, PO still `SUBMITTED`.
**MAN:** Using the 2-line PO from C6 (line 1 `SKU-1001` ×100, line 2 `SKU-1002` ×10):
```
curl -s -X POST localhost:8000/purchase-orders/<po-id>/receive \
  -H 'content-type: application/json' -H 'Idempotency-Key: r1' \
  -d '{"received_by":"warehouse-jane",
       "line_items":[{"po_line_id":"<line1-id>","qty_received":90}]}' | jq
```
→ `GET` shows line 1 `qty_received 90`, PO still `SUBMITTED`. Attempt `20` more on line 1
(`-H 'Idempotency-Key: r2'`) → `422 QTY_EXCEEDS_ORDERED` (would be 110 > 100; PO still
`SUBMITTED`, so the qty invariant is the reachable error). Then receive line 1 `10` (`r3`)
and line 2 `10` (`r4`) → all lines complete → PO `RECEIVED`. Any further receive (`r5`) →
`409 INVALID_STATE_TRANSITION`.

### C9 — Get full PO detail with per-line receipt status
**What:** `GET /purchase-orders/{id}` returns everything an agent needs to decide the next
P2P step in one call.

**Rules:** Response includes PO header (`id`, `vendor` summary, `status`, `created_at`),
totals (`ordered_value`, `received_value`, `outstanding_value`), and per line: `po_line_id`,
`sku`, `qty_ordered`, `qty_received`, `qty_outstanding`, `unit_cost`, `line_ordered_value`,
`line_received_value`, and `receipt_status ∈ {NOT_RECEIVED, PARTIAL, RECEIVED}`. Unknown id
→ `404 PO_NOT_FOUND`.

**AUTO:** After a partial receipt, per-line `receipt_status` and the header
`received_value`/`outstanding_value` are arithmetically consistent with the receipts.
**MAN:** `GET` the partially-received PO → one line `PARTIAL`, one `NOT_RECEIVED`,
`outstanding_value` equals ordered minus received.

---

## Invoice Matching

> Invoice status machine: `PENDING → MATCHED → APPROVED (→ PAID)`. `PAID` is out of core
> scope (no payment endpoint); it exists in the model but is never set by Core.

### C10 — Create an invoice linked to a PO `[RR]`
**What:** `POST /invoices` records a vendor bill against a PO. Header-level `amount` only
(no line items, no tax/freight per decision 1.4).

**Rules:**
- Request: `vendor_id`, `po_id`, `invoice_number`, `amount` (Decimal > 0, ≤ 2dp).
- **PO must be invoiceable `[RR]`:** the PO must be at least `SUBMITTED`. Against a `DRAFT`
  PO → `422 PO_NOT_INVOICEABLE` (`details.po_status`, `hint` = submit/receive the PO first).
  (Full receipt is enforced later at match time, so `SUBMITTED` is sufficient at creation —
  this allows the receive-then-invoice flow.)
- Vendor on the invoice **must equal** the PO's vendor → else `422 VENDOR_PO_MISMATCH`.
- **Duplicate guard (AP control against double payment):** (`vendor_id`, `invoice_number`)
  must be unique → `409 DUPLICATE_INVOICE`.
- **One invoice per PO** in core: if the PO already has an invoice → `409
  PO_ALREADY_INVOICED` (multi-invoice is a Non-Goal/Open Question). **Check order `[RR]`:** the
  `DUPLICATE_INVOICE` guard is evaluated *before* `PO_ALREADY_INVOICED`, so re-posting an
  existing `(vendor, invoice_number)` reports `DUPLICATE_INVOICE` even on an already-invoiced PO.
- Unknown PO/vendor → `404`. `amount <= 0` or `amount` with >2dp → `422 INVALID_AMOUNT`.
- Created invoice has `status = PENDING`.

**AUTO:** Happy path `201 PENDING`; duplicate `(vendor,number)` → `409 DUPLICATE_INVOICE`;
vendor≠PO.vendor → `422 VENDOR_PO_MISMATCH`; second invoice on a PO → `409
PO_ALREADY_INVOICED`; invoice against a `DRAFT` PO → `422 PO_NOT_INVOICEABLE`;
`amount <= 0` and `amount` with >2dp → `422 INVALID_AMOUNT`.
**MAN:** Submit + create an invoice for the PO with `amount 1250.00` → `201 PENDING`. POST
the same `invoice_number` again → `409 DUPLICATE_INVOICE`.

### C11 — 3-way match `[RR]`
**What:** `POST /invoices/{id}/match` verifies the invoice against the PO and goods receipts
and, if safe, moves `PENDING → MATCHED`.

**Rules (strict, no tolerance — decision 1.3; partial blocks — decision 1.2):**
- Match presupposes the PO is `SUBMITTED`/`RECEIVED` (guaranteed by C10's invoiceable rule).
- **Received goods value** = Σ over PO lines of `qty_received * unit_cost`.
- **Block if receipt incomplete:** if any line has `qty_received < qty_ordered` →
  `422 RECEIPT_INCOMPLETE`, invoice stays `PENDING`. `[RR]` `details.shortfalls` lists each
  short line `{ po_line_id, sku, qty_ordered, qty_received, qty_outstanding }` and `hint` =
  receive the remainder — so an agent can build the corrective `receive` call from the error
  alone. (Decision 1.2: a partial receipt blocks; it does not flag-and-pass. This subsumes
  "PO never received.")
- **Match equality — exact `[RR]` (DECIDED, Open Q1 resolved):** with goods fully received,
  `received_goods_value == ordered_value`. Then:
  - `invoice.amount == received_goods_value` → `200 MATCHED`.
  - `invoice.amount > received_goods_value` → `422 AMOUNT_EXCEEDS_RECEIVED`
    (`details.invoice_amount`, `details.received_goods_value`) — the overpayment guard.
  - `invoice.amount < received_goods_value` → `422 AMOUNT_BELOW_RECEIVED` (same details).
  - *Rationale:* exact match prevents the under-billing case where we'd otherwise approve and
    `CLOSE` the PO having booked **less** expense/AP than goods received, with no corrective
    invoice possible (one-invoice-per-PO). See Open Q1 for the alternative (`amount <=`).
- Only from `PENDING`; re-matching a `MATCHED` invoice → idempotent `200 noop`. From
  `APPROVED`/`PAID` → `409 INVALID_STATE_TRANSITION`. Unknown id → `404 INVOICE_NOT_FOUND`.

**AUTO:**
- Full receipt + `amount == received_value` → `200 MATCHED`.
- Partial receipt (any line short) + any amount → `422 RECEIPT_INCOMPLETE`; for a 2-line PO
  with one short line, `details.shortfalls` lists exactly that line with correct
  `qty_outstanding`.
- Full receipt + `amount` one cent over → `422 AMOUNT_EXCEEDS_RECEIVED`.
- Full receipt + `amount` one cent under → `422 AMOUNT_BELOW_RECEIVED` (exact-match rule).
- Re-match MATCHED → `noop`; match an APPROVED invoice → `409`.
**MAN:** With the PO fully received, match the `1250.00` invoice → `200 MATCHED`. Create a
second PO, receive it partially, invoice it, match → `422 RECEIPT_INCOMPLETE` (with
`shortfalls`). Over-bill an otherwise-valid invoice → `422 AMOUNT_EXCEEDS_RECEIVED`.

---

## GL Posting

### C12 — Approve a matched invoice and post balanced GL entries (GAAP) `[RR]`
**What:** `POST /invoices/{id}/approve` approves a `MATCHED` invoice, auto-generates GL
entries, and moves `MATCHED → APPROVED`, then sets the PO `→ CLOSED`.

**Rules:**
- **Reject if not MATCHED** → `422 INVOICE_NOT_MATCHED` (covers PENDING and any non-matched
  state). Unknown id → `404`.
- **GL postings (GAAP — decision 1.1, reverse of the brief's literal text):**
  - **Debit** the **Expense** account chosen by the vendor's `category` (`MATERIALS`→`5000`,
    `SERVICES`→`5100`) for `invoice.amount`.
  - **Credit** **AP Control** (`2000`) for `invoice.amount`.
  - If the vendor's category has no mapped expense account → `422
    NO_EXPENSE_ACCOUNT_FOR_CATEGORY` (defensive; seed data prevents this).
- **Balance invariant:** for the invoice, Σ debits == Σ credits (== `invoice.amount`).
  Entries are immutable once posted (no edit/delete endpoint). Each `GLEntry` records
  `invoice_id`, `account_code`, `debit`, `credit`, `posted_at`.
- **Atomicity `[RR]`:** the invoice→`APPROVED` transition, the two GL postings, and the
  PO→`CLOSED` transition occur in **one transaction** — all commit or none. Because the step
  is atomic, the partial state (`APPROVED` invoice + non-`CLOSED` PO) is never persisted; a
  re-approve therefore always finds the combined end-state (invoice `APPROVED` **and** its PO
  `CLOSED`) and returns the idempotent `200 noop` without re-posting GL. (Single-process dev
  server, no crash-recovery in scope — see Non-Goals.)

**AUTO:**
- Approve a MATCHED `MATERIALS` invoice → `200 APPROVED`; exactly two GL entries; debit
  `5000`, credit `2000`; **Σ debits == Σ credits == amount**; PO → `CLOSED`.
- **Approve a MATCHED `SERVICES` invoice (vendor `v-bright`) → debit `5100`, credit `2000`,
  balanced** `[RR]` (proves the second expense branch).
- Approve a PENDING/over-billed invoice → `422 INVOICE_NOT_MATCHED`.
- Re-approve → `noop`, still exactly two GL entries (no duplicates).
**MAN:**
```
curl -s -X POST localhost:8000/invoices/<id>/approve | jq
```
→ `200 APPROVED`; GL shows `debit 5000 1250.00` and `credit 2000 1250.00` (sums equal);
`GET` the PO → `status CLOSED`. Repeat the full flow on `v-bright` → `debit 5100`.

---

## Validation (cross-cutting invariants — brief item 4)

### C13 — Enforced business invariants `[RR]`
**What:** Invariants are enforced in code (never trusting the caller), each with a stable
error code (see Appendix A), and each pinned by at least one adversarial test (CLAUDE.md).

**The enforced invariants** (this is the list of *rules*; Appendix A is the full *code*
registry):
1. Inactive vendors cannot have **new** POs created → `VENDOR_INACTIVE` (C6). (Existing POs
   for a vendor that later goes inactive continue their lifecycle — see Open Q3.)
2. Cannot receive more than ordered, cumulatively → `QTY_EXCEEDS_ORDERED` (C8).
3. Cannot approve an invoice that is not `MATCHED` → `INVOICE_NOT_MATCHED` (C12).
4. Cannot match across an incomplete receipt → `RECEIPT_INCOMPLETE` (C11).
5. Cannot bill above the received value → `AMOUNT_EXCEEDS_RECEIVED`; nor below it
   (exact-match) → `AMOUNT_BELOW_RECEIVED` (C11).
6. No duplicate `(vendor, invoice_number)` → `DUPLICATE_INVOICE` (C10).
7. Illegal state transitions are rejected for every status machine →
   `INVALID_STATE_TRANSITION` (C7, C8, C11). (C12/approve expresses its only
   illegal-from-state rejection as `INVOICE_NOT_MATCHED` (422), not a 409 — see #3.)
8. An invoice cannot be created against a non-`SUBMITTED` PO → `PO_NOT_INVOICEABLE` (C10).
9. All quantities `> 0`, all money `> 0` and ≤ 2dp → `INVALID_QUANTITY` /
   `INVALID_UNIT_COST` / `INVALID_AMOUNT`.
10. Multi-line receipts are atomic (no partial writes) — see C8.

**AUTO:** A dedicated red-team test module asserts each invariant above with a hostile input
and confirms **state is unchanged after rejection** (no partial writes), including the
mixed valid/invalid multi-line receipt (C8) and a hostile `X-Trace-Id` (C14).
**MAN:** Spot-check #1 and #2 via the curls in C6 and C8.

### C14 — Minimal observability for agent traceability `[RR]`
**What:** Enough tracing to answer "what did the agent do across this P2P run?"

**Rules:** Each request gets/propagates a `trace_id`: accept inbound `X-Trace-Id` **only if
it matches `^[A-Za-z0-9._-]{1,128}$`** `[RR]`; otherwise ignore it and generate a fresh id.
The value written to logs and echoed back is always the validated/generated one — never a
raw inbound string (prevents log-line injection / header splitting). Structured one-line log
per request: `trace_id`, method, path, resulting `code`/status, key ids
(po_id/invoice_id). `trace_id` echoed in `meta` and the `X-Trace-Id` response header (C1).

**AUTO:**
- `X-Trace-Id: t-123` is echoed in `meta.trace_id` and header; absent → a non-empty id is
  generated.
- A request with `X-Trace-Id` containing CR/LF, control/non-ASCII chars, or >128 chars →
  replaced by a generated id; the hostile value never appears in the log line or the
  response header.
**MAN:** `curl -i -H 'X-Trace-Id: t-abc' localhost:8000/health` → response header
`X-Trace-Id: t-abc`.

---

# STRETCH (ordered by ascending ambition)

### S1 — Vendor AP exposure (least ambitious: a read aggregation)
**What:** `GET /vendors/{id}/exposure` returns total outstanding AP liability for a vendor.

**Rules:** Outstanding AP = Σ `amount` of the vendor's invoices that represent a recognized,
unpaid liability — i.e. status `APPROVED` (GL posted) and not `PAID`. Response:
`{ vendor_id, outstanding_ap, currency:"USD", invoice_count, as_of }`. Unknown vendor →
`404 VENDOR_NOT_FOUND`. (Whether `MATCHED`-but-not-approved invoices should count is Open Q5; default =
APPROVED-only, since the liability is recognized at GL posting. Note: goods received but not
yet approved are **not** reflected here — see the GR/IR Non-Goal.)

**AUTO:** With one approved `1250.00` invoice, exposure == `1250.00`, `invoice_count == 1`;
a vendor with none → `0.00`. Money renders 2dp.
**MAN:** Approve an invoice, then `GET /vendors/<id>/exposure` → `outstanding_ap "1250.00"`.

### S2 — Async credit-limit breach flagging (mid: background processing + state) `[RR]`
**What:** A background task flags a vendor when its total open AP exceeds the vendor's
`credit_limit`.

**Rules:** Add `credit_limit` to Vendor (seed values). On **every invoice approval**, a
recompute of the vendor's open AP is enqueued (single, defined trigger — not "and/or an
interval"). On breach it sets a **`credit_hold` flag on the Vendor resource** (canonical
location) and emits a `CREDIT_LIMIT_EXCEEDED` event/log. Must be idempotent (re-running
doesn't duplicate flags) and must not block the request path. **Deterministic completion
handle:** a test-mode runs the recompute inline (or the approval returns a task id to await,
or the test asserts the emitted `CREDIT_LIMIT_EXCEEDED` event) — no unbounded polling.

**AUTO:** Seed a low `credit_limit`; approve invoices past it → vendor `credit_hold == true`
asserted deterministically (inline test-mode / task result / emitted event), not by polling;
under the limit → false; re-run → no duplicate flags/events.
**MAN:** Lower a vendor's limit, approve an invoice over it, `GET` the vendor →
`credit_hold true`.

### S3 — Natural-language agent wrapper (most ambitious: NL → tool calls) `[RR]`
**What:** `POST /agent/execute` takes an instruction like *"Create a PO for 50 units of
SKU-9234 from vendor ACME at $12.50/unit"*, parses it, and executes it via this API's own
service layer, returning the structured result.

**Rules:**
- Request `{ instruction: string }`. The wrapper maps intent → one of the Core operations
  using the same service layer (no business-logic duplication).
- Resolves vendor by name, SKU by code; on ambiguity/not-found returns
  `422 AGENT_RESOLUTION_FAILED` with candidates in `details` + a `hint` (don't guess silently).
- Unsupported intent → `422 AGENT_UNSUPPORTED_INTENT`.
- Returns the same envelope (C1): the executed operation's result under `data`, plus
  `meta.parsed_intent` (the structured action derived) for auditability.
- Support at least PO creation for this build.
- Determinism: if an LLM does the parsing, low/zero temperature; the parsing step is
  isolated so it can be unit-tested with a stub.

**AUTO:** With a stubbed parser, the sample instruction creates the expected PO (right
vendor, sku, qty 50, unit_cost 12.50); an ambiguous vendor name → `422
AGENT_RESOLUTION_FAILED` with candidates; an unsupported instruction → `422
AGENT_UNSUPPORTED_INTENT`.
**MAN:** `POST /agent/execute` with the sample instruction → a PO is created and returned;
`meta.parsed_intent` shows the structured action.

---

# Non-Goals (explicitly out of scope)

- Tax & freight on invoices (decision 1.4).
- Tolerance bands on matching (decision 1.3) — strict only.
- Multi-currency (USD assumed throughout).
- Authentication / authorization / multi-tenancy.
- A payment endpoint / reaching `PAID` (Core recognizes liability at approval only).
- **GR/IR (Goods-Received/Invoice-Received) accrual at receipt `[RR]`.** Per the brief's
  `GLEntry(invoice_id)`-only model, GL posts **only at approval** (C12); goods received but
  not yet approved are therefore not recognized as a liability and do not appear in S1
  exposure. This is a deliberate simplification with a known understated-liability risk at
  period end.
- Multiple invoices per PO, and invoice-level line items (Core is one header-amount invoice
  per PO) — candidate Open Question / future scope.
- PO cancel/close as an explicit action (Open Q4); a fully-`RECEIVED`, un-approved PO is a
  legitimate resting state.
- Concurrency/locking guarantees beyond idempotency keys (single-process dev server).
- Fractional quantities.

---

# Open Questions / Assumptions to confirm with the interviewer

Reasonable defaults are baked in above. **Q1 and Q7 are now RESOLVED** (confirmed by Aaron,
2026-06-19); the rest remain defaults still worth confirming (CLAUDE.md: surface edge cases
before building):

1. **Match equality `[RR]` — RESOLVED: exact equality.** `amount == received value`; reject
   over (`AMOUNT_EXCEEDS_RECEIVED`) and under (`AMOUNT_BELOW_RECEIVED`). Chosen over the
   literal `<=` reading of decision 1.3 to avoid booking less expense/AP than goods received
   under one-invoice-per-PO.
2. **One invoice per PO:** Default = enforce one invoice per PO (`PO_ALREADY_INVOICED`).
   Confirm multi-invoice is out of scope.
3. **Vendor deactivated mid-flight:** Default = block only *new* PO creation; existing POs
   continue. Should `submit`/`receive`/`invoice` on a now-inactive vendor also be blocked?
4. **`CLOSED` trigger:** Default = approving the invoice closes the PO; no explicit
   cancel/close. Acceptable, or add an explicit `POST .../close`?
5. **Exposure scope:** Default = `APPROVED`-and-unpaid only. Should `MATCHED` (not yet
   approved) invoices count toward exposure too?
6. **Stack:** Default = Python/FastAPI/SQLAlchemy/SQLite at `:8000`. Confirm acceptable.
7. **Core scope `[RR]` — RESOLVED: all of C1–C14 is must-ship**, including idempotency-key
   replay, observability, and the AUTO test suites (a deliberate raise above the brief's
   "tests are a bonus"). Stretch S1–S3 remain optional.

---

# Appendix A — Error code registry (authoritative) `[RR]`

Every code the service can emit. `code` is the contract; status is a coarse hint. Rows whose
"Emitted by" is `S2`/`S3` are **Stretch** codes — only reachable when that Stretch item is
built. Rows marked **transport (C1)** `[impl]` are framework-level codes the envelope layer
emits so that *every* response — including unknown route, wrong method, malformed body, and
unexpected crashes — uses the C1 envelope (added during Step 1 implementation).

| Code | HTTP | Emitted by | Meaning |
|---|---|---|---|
| `VALIDATION_ERROR` | 400 | transport (C1) `[impl]` | request body failed validation (field errors in `details`) |
| `NOT_FOUND` | 404 | transport (C1) `[impl]` | no route matches the path |
| `METHOD_NOT_ALLOWED` | 405 | transport (C1) `[impl]` | HTTP method not allowed for the path |
| `INTERNAL_ERROR` | 500 | transport (C1) `[impl]` | unexpected/unhandled server error (no detail leaked) |
| `VENDOR_NOT_FOUND` | 404 | C6/C10/S1 | vendor id does not exist (S1 = Stretch) |
| `VENDOR_INACTIVE` | 422 | C6 | new PO against an inactive vendor |
| `PO_NOT_FOUND` | 404 | C7/C8/C9/C10 | PO id does not exist |
| `PO_NO_LINE_ITEMS` | 422 | C6 | PO created with no line items |
| `INVALID_QUANTITY` | 422 | C6/C8 | quantity ≤ 0 |
| `INVALID_UNIT_COST` | 422 | C6 | unit_cost ≤ 0 or >2dp |
| `INVALID_AMOUNT` | 422 | C10 | invoice amount ≤ 0 or >2dp |
| `INVALID_STATE_TRANSITION` | 409 | C7/C8/C11 | operation illegal from current status |
| `IDEMPOTENCY_KEY_REQUIRED` | 400 | C8 | `receive` called without an `Idempotency-Key` |
| `IDEMPOTENCY_KEY_REUSED` | 409 | C6/C8/C10 | same `(method, resolved route incl. path id, key)` replayed with a different body |
| `LINE_NOT_ON_PO` | 422 | C8 | receipt references a line/SKU not on the PO |
| `AMBIGUOUS_SKU_LINE` | 422 | C8 | SKU-keyed receipt where the SKU spans multiple PO lines |
| `QTY_EXCEEDS_ORDERED` | 422 | C8 | cumulative received would exceed ordered |
| `PO_NOT_INVOICEABLE` | 422 | C10 | invoice against a PO not yet `SUBMITTED` |
| `VENDOR_PO_MISMATCH` | 422 | C10 | invoice vendor ≠ PO vendor |
| `DUPLICATE_INVOICE` | 409 | C10 | `(vendor, invoice_number)` already exists |
| `PO_ALREADY_INVOICED` | 409 | C10 | PO already has an invoice (one-per-PO) |
| `INVOICE_NOT_FOUND` | 404 | C11/C12 | invoice id does not exist |
| `RECEIPT_INCOMPLETE` | 422 | C11 | match attempted before all lines fully received |
| `AMOUNT_EXCEEDS_RECEIVED` | 422 | C11 | invoice amount > received goods value |
| `AMOUNT_BELOW_RECEIVED` | 422 | C11 | invoice amount < received goods value (exact-match) |
| `INVOICE_NOT_MATCHED` | 422 | C12 | approve attempted on a non-`MATCHED` invoice |
| `NO_EXPENSE_ACCOUNT_FOR_CATEGORY` | 422 | C12 | vendor category has no mapped expense account |
| `CREDIT_LIMIT_EXCEEDED` | (event/log) | S2 | vendor open AP exceeds credit limit |
| `AGENT_RESOLUTION_FAILED` | 422 | S3 | NL wrapper could not resolve vendor/SKU |
| `AGENT_UNSUPPORTED_INTENT` | 422 | S3 | NL wrapper does not support the requested action |

**AUTO:** a test asserts the codes the **built** surface can emit are a **subset** of this
table, and that every **Core** code in the table is reachable by some Core path — **except the
defensive code `NO_EXPENSE_ACCOUNT_FOR_CATEGORY`, which the seeded chart of accounts makes
unreachable via the API; it is instead proven by a unit test on the category→account
mapping.** The three Stretch codes (`S2`/`S3` rows) are included in the equality only when the
corresponding Stretch item is implemented.
