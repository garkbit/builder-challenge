# Purchase-to-Pay API — Build Plan

Ordered, discrete, independently verifiable steps derived from [REQUIREMENTS.md](REQUIREMENTS.md),
[ARCHITECTURE.md](ARCHITECTURE.md), [GUARDRAILS.md](GUARDRAILS.md), and [EVALS.md](EVALS.md).

**How to work each step** (CLAUDE.md): build the slice, write its tests, run the manual
validation below, do a quick adversarial pass, then commit before moving on. Each step ends
in something runnable you can verify by hand — no step depends on a later one. Requirement IDs
(`C#`/`S#`) and codes refer to REQUIREMENTS.md / its Appendix A.

Assumed stack: Python + FastAPI + SQLAlchemy + SQLite, served at `http://localhost:8000`.
Validation commands assume the server is running (`uvicorn app.main:app --reload`) and `jq`
is installed. Shell snippets that capture an id (`PO=$(...)`) chain into the next check.

**Reusable validation helpers** (paste into your shell once; the adversarial checks below use
them so each case builds its *own* fresh fixture and runs independently):
```bash
# create a single-line PO, echo its id:           mk_po <vendor> <sku> <qty> <cost>
mk_po(){ curl -s -X POST localhost:8000/purchase-orders -H 'content-type: application/json' \
  -d "{\"vendor_id\":\"$1\",\"line_items\":[{\"sku\":\"$2\",\"qty_ordered\":$3,\"unit_cost\":$4}]}" | jq -r .data.id; }
# submit + fully receive a single-line PO:         recv_full <po_id>
recv_full(){ curl -s -X POST localhost:8000/purchase-orders/$1/submit >/dev/null
  L=$(curl -s localhost:8000/purchase-orders/$1|jq -r '.data.line_items[0].po_line_id')
  Q=$(curl -s localhost:8000/purchase-orders/$1|jq -r '.data.line_items[0].qty_ordered')
  curl -s -X POST localhost:8000/purchase-orders/$1/receive -H 'content-type: application/json' \
    -H "Idempotency-Key: k-$1" -d "{\"received_by\":\"qa\",\"line_items\":[{\"po_line_id\":\"$L\",\"qty_received\":$Q}]}" >/dev/null; }
# create an invoice, echo its id:                  mk_inv <vendor> <po_id> <number> <amount>
mk_inv(){ curl -s -X POST localhost:8000/invoices -H 'content-type: application/json' \
  -d "{\"vendor_id\":\"$1\",\"po_id\":\"$2\",\"invoice_number\":\"$3\",\"amount\":$4}" | jq -r .data.id; }
```

---

# CORE STEPS

### Step 1 — Project scaffold, response envelope, error model, health, tracing (C1, C5, C14)
- **Goal:** A runnable FastAPI app where *every* response already uses the C1 envelope, a
  single `AppError`→envelope exception handler is wired, and a `trace_id` is generated/echoed.
  This is the contract spine every later step plugs into.
- **Files:** `pyproject.toml`/`requirements.txt`, `README.md`, `app/main.py`, `app/db.py`
  (in-memory SQLite engine/session), `app/api/envelope.py` (success/error/collection
  builders), `app/domain/errors.py` (`AppError` + code→status/message/hint registry seeded
  with `PO_NOT_FOUND`), `app/api/health.py` (C5), `app/observability.py` (trace middleware:
  validate inbound `X-Trace-Id` against `^[A-Za-z0-9._-]{1,128}$` else generate; echo in
  `meta` + header; structured log line).
- **Validate:**
  - `curl -s localhost:8000/health | jq` → `{"data":{"status":"ok"},"meta":{"trace_id":...},"error":null}`, HTTP 200.
  - `pytest tests/test_envelope_handler.py -q` → a deliberately-raised `AppError` renders the C1 error envelope (`data==null`, non-empty `error.code`/`message`/`hint`, correct HTTP status). *(The live `GET /purchase-orders/<unknown>` → `PO_NOT_FOUND` check lands in Step 4, once that route exists — see the dependency note below.)*
  - `curl -si -H 'X-Trace-Id: t-abc' localhost:8000/health | grep -i x-trace-id` → `X-Trace-Id: t-abc`.
  - `curl -si -H 'X-Trace-Id: bad$(printf "\r\n")inject' localhost:8000/health | grep -i x-trace-id` → a *generated* id (the hostile value is not echoed).

### Step 2 — Domain core: money, enums, state machine, error registry (C2, parts of C13)
- **Goal:** Correctness-critical primitives with **unit tests only** (no endpoints yet): money
  parse/quantize/render (`Decimal`, `ROUND_HALF_UP`, 2-dp string), status enums, the allowed
  state-transition table + `assert_transition` guard, and the full Appendix A registry.
- **Files:** `app/domain/money.py`, `app/domain/enums.py`, `app/domain/state_machine.py`,
  extend `app/domain/errors.py` (all codes), `tests/unit/test_money.py`,
  `tests/unit/test_state_machine.py`, `tests/unit/test_error_registry.py`.
- **Validate:**
  - `pytest tests/unit -q` → all pass. Includes: `render(0.125)=="0.13"`, `render(2.675)=="2.68"`, `render(-0.005)=="-0.01"`, no `"-0.00"`; `>2dp` input raises `INVALID_*`; a `0.1+0.2` no-float-drift property; every code in the registry has a status + non-empty hint; legal transitions allowed and one illegal transition per machine rejected.

### Step 3 — Persistence, deterministic seed, read endpoints (C4 + supporting reads)
- **Goal:** ORM entities created on startup and seeded deterministically; cheap reads so later
  steps have data to act on.
- **Files:** `app/domain/models.py` (Vendor, Account, Sku, PurchaseOrder, POLineItem,
  GoodsReceipt, GoodsReceiptLineItem, Invoice, GLEntry), `app/seed.py`, `app/api/vendors.py`
  (`GET /vendors`, `GET /vendors/{id}`), `app/api/skus.py` (`GET /skus`), register routers +
  seed-on-startup in `app/main.py`, `tests/test_seed.py`.
- **Validate:**
  - `curl -s localhost:8000/vendors | jq '.data.items | length'` → `4`; the list is ordered by `id`; `v-defunct` has `is_active=false`, `v-bright` is active `SERVICES`.
  - `curl -s localhost:8000/skus | jq '.data.items[].sku'` includes `SKU-1001`, `SKU-1002`, `SKU-9234`.
  - Restart the app, re-fetch `/vendors` → identical ids (`v-acme`, …) (deterministic seed).

### Step 4 — Create & read a purchase order (C6, C9)
- **Goal:** `POST /purchase-orders` creates a validated `DRAFT` PO with line items and stable
  `po_line_id`s; `GET /purchase-orders/{id}` returns header, totals, and per-line receipt
  status (all `NOT_RECEIVED` initially).
- **Files:** `app/api/purchase_orders.py`, `app/services/po_service.py`,
  Pydantic request/response models, `tests/test_po_create.py`.
- **Validate:**
  - `PO=$(curl -s -X POST localhost:8000/purchase-orders -H 'content-type: application/json' -d '{"vendor_id":"v-acme","line_items":[{"sku":"SKU-1001","qty_ordered":100,"unit_cost":10.00},{"sku":"SKU-1002","qty_ordered":10,"unit_cost":25.00}]}' | jq -r .data.id)` → 201; `curl -s localhost:8000/purchase-orders/$PO | jq '.data.ordered_value'` → `"1250.00"`, status `DRAFT`, each line `qty_received==0`, `receipt_status=="NOT_RECEIVED"`.
  - Inactive vendor: same POST with `"vendor_id":"v-defunct"` → `422`, `error.code=="VENDOR_INACTIVE"`.
  - Empty `line_items` → `422 PO_NO_LINE_ITEMS`; `qty_ordered:0` → `422 INVALID_QUANTITY`; `unit_cost:1.005` → `422 INVALID_UNIT_COST`.
  - Unknown PO (the live envelope check deferred from Step 1): `curl -s -o /dev/null -w '%{http_code}' localhost:8000/purchase-orders/nope` → `404`; body `error.code=="PO_NOT_FOUND"`, non-empty `hint`, `data==null`.

### Step 5 — Submit a purchase order (C7)
- **Goal:** `POST /purchase-orders/{id}/submit` moves `DRAFT→SUBMITTED`, idempotent no-op on
  re-submit, rejects illegal transitions.
- **Files:** extend `app/api/purchase_orders.py`, `app/services/po_service.py`,
  `tests/test_po_submit.py`.
- **Validate:**
  - `curl -s -X POST localhost:8000/purchase-orders/$PO/submit | jq '.data.status'` → `"SUBMITTED"`.
  - Repeat → 200 with `.meta.noop==true`, status still `SUBMITTED`.
  - Submit on a `does-not-exist` id → `404 PO_NOT_FOUND`.

### Step 6 — Idempotency mechanism + goods receipt (C3, C8)
- **Goal:** Reusable idempotency store keyed by `(method, resolved route, key)` with
  replay-before-state-gate semantics (equal body → replay; same key + **different** body →
  `409 IDEMPOTENCY_KEY_REUSED`); `POST /purchase-orders/{id}/receive` (key **required**)
  with partial/cumulative receipt, per-line `qty_received` cap, ambiguous-SKU + not-on-PO
  handling, atomic multi-line, and `→RECEIVED` when all lines complete. Retrofit the
  *optional* key onto `POST /purchase-orders` (C6).
- **Files:** `app/domain/idempotency.py`, `app/services/receipt_service.py`, extend
  `app/api/purchase_orders.py`, `tests/test_receive.py`, `tests/test_idempotency.py`.
- **Validate:** (PO from Step 4, now `SUBMITTED`; 2 lines — SKU-1001 ×100, SKU-1002 ×10)
  - `L1=$(curl -s localhost:8000/purchase-orders/$PO|jq -r '.data.line_items[0].po_line_id'); L2=$(curl -s localhost:8000/purchase-orders/$PO|jq -r '.data.line_items[1].po_line_id')`
  - Receive 90 of L1: `curl -s -X POST localhost:8000/purchase-orders/$PO/receive -H 'content-type: application/json' -H 'Idempotency-Key: r1' -d "{\"received_by\":\"jane\",\"line_items\":[{\"po_line_id\":\"$L1\",\"qty_received\":90}]}" | jq '.data.status'` → `"SUBMITTED"`.
  - **C9 partial detail:** `curl -s localhost:8000/purchase-orders/$PO | jq '{o:.data.outstanding_value, s:[.data.line_items[].receipt_status]}'` → L1 `PARTIAL` (qty_outstanding 10), L2 `NOT_RECEIVED`, `outstanding_value=="350.00"` (1250 − 900).
  - Replay r1 (same key, same body) → `.meta.idempotent_replay==true`; `qty_received` still 90 (applied once).
  - Same key `r1` + **different** body (`qty_received:5`) → `409 IDEMPOTENCY_KEY_REUSED`, unchanged.
  - Receive L1 again with **no** `Idempotency-Key` header → `400 IDEMPOTENCY_KEY_REQUIRED`.
  - Over-receive L1 by 20 (key `r2`): `curl -s -X POST localhost:8000/purchase-orders/$PO/receive -H 'content-type: application/json' -H 'Idempotency-Key: r2' -d "{\"received_by\":\"jane\",\"line_items\":[{\"po_line_id\":\"$L1\",\"qty_received\":20}]}" | jq -r .error.code` → `QTY_EXCEEDS_ORDERED` (would be 110>100), PO still `SUBMITTED`.
  - Finish L1 (`r3`, qty 10) and L2 (`r4`, qty 10) → PO `RECEIVED`. A fresh further receive (`r5`) → `409 INVALID_STATE_TRANSITION`; but replaying `r4` (same key+body) → original `200`, not 409.
  - **Optional-key retrofit on `POST /purchase-orders`:** same key `c1` twice (same body) → replay (`meta.idempotent_replay`); key `c1` + different body → `409 IDEMPOTENCY_KEY_REUSED`.

### Step 7 — Create an invoice against a PO (C10)
- **Goal:** `POST /invoices` creates a `PENDING` invoice with the duplicate guard
  (`DUPLICATE_INVOICE`), the **one-invoice-per-PO** guard (`PO_ALREADY_INVOICED`, evaluated
  *after* the duplicate guard), vendor-match, invoiceable-PO, and amount validation. Honor the
  optional `Idempotency-Key` (C3).
- **Files:** `app/api/invoices.py`, `app/services/invoice_service.py` (create), `GET /invoices/{id}`,
  `tests/test_invoice_create.py`.
- **Validate:** (PO from Step 4, now `RECEIVED`)
  - `INV=$(mk_inv v-acme $PO INV-1 1250.00)` → 201. Read back: `curl -s localhost:8000/invoices/$INV | jq '{s:.data.status,a:.data.amount}'` → `{"s":"PENDING","a":"1250.00"}`.
  - **One-invoice-per-PO:** a second, *distinct-number* invoice on `$PO` → `curl -s -X POST localhost:8000/invoices -H 'content-type: application/json' -d "{\"vendor_id\":\"v-acme\",\"po_id\":\"$PO\",\"invoice_number\":\"INV-2\",\"amount\":1250.00}" | jq -r .error.code` → `PO_ALREADY_INVOICED` (409).
  - **Duplicate in isolation** (fresh PO so only the duplicate guard fires): `PO_x=$(mk_po v-acme SKU-1001 1 1.00); curl -s -X POST localhost:8000/purchase-orders/$PO_x/submit >/dev/null; curl -s -X POST localhost:8000/invoices -H 'content-type: application/json' -d "{\"vendor_id\":\"v-acme\",\"po_id\":\"$PO_x\",\"invoice_number\":\"INV-1\",\"amount\":1.00}" | jq -r .error.code` → `DUPLICATE_INVOICE` (409).
  - Vendor mismatch (`v-global` against `$PO`'s `v-acme`) → `422 VENDOR_PO_MISMATCH`.
  - Invoiceable: `PO_d=$(mk_po v-acme SKU-1001 1 1.00)` (leave `DRAFT`); invoice against `$PO_d` → `422 PO_NOT_INVOICEABLE`.
  - `amount:0` or `>2dp` → `422 INVALID_AMOUNT`.
  - Optional key: `POST /invoices` with `Idempotency-Key: i1` twice (same body) → replay (`meta.idempotent_replay`); key `i1` + different body → `409 IDEMPOTENCY_KEY_REUSED`.

### Step 8 — 3-way match (C11)
- **Goal:** `POST /invoices/{id}/match` — partial receipt blocks; exact-equality match;
  overpayment and under-bill guards; `→MATCHED`.
- **Files:** extend `app/services/invoice_service.py` (match), `app/api/invoices.py`,
  `tests/test_match.py`.
- **Validate:** ($INV is the `1250.00` invoice on the fully-received `$PO`)
  - `curl -s -X POST localhost:8000/invoices/$INV/match | jq '.data.status'` → `"MATCHED"`.
  - **Over-bill** (fresh fixture, received value 1300.00): `PO_o=$(mk_po v-acme SKU-1001 100 13.00); recv_full $PO_o; INV_o=$(mk_inv v-acme $PO_o INV-OVER 1400.00); curl -s -X POST localhost:8000/invoices/$INV_o/match | jq -r .error.code` → `AMOUNT_EXCEEDS_RECEIVED`; `curl -s localhost:8000/invoices/$INV_o | jq -r .data.status` → still `PENDING`.
  - **Under-bill:** `PO_u=$(mk_po v-acme SKU-1001 100 13.00); recv_full $PO_u; INV_u=$(mk_inv v-acme $PO_u INV-UNDER 1200.00); curl -s -X POST localhost:8000/invoices/$INV_u/match | jq -r .error.code` → `AMOUNT_BELOW_RECEIVED`.
  - **Partial blocks:** `PO_p=$(mk_po v-acme SKU-1001 100 10.00); curl -s -X POST localhost:8000/purchase-orders/$PO_p/submit >/dev/null; LP=$(curl -s localhost:8000/purchase-orders/$PO_p|jq -r '.data.line_items[0].po_line_id'); curl -s -X POST localhost:8000/purchase-orders/$PO_p/receive -H 'content-type: application/json' -H 'Idempotency-Key: p1' -d "{\"received_by\":\"qa\",\"line_items\":[{\"po_line_id\":\"$LP\",\"qty_received\":50}]}" >/dev/null; INV_p=$(mk_inv v-acme $PO_p INV-PART 500.00); curl -s -X POST localhost:8000/invoices/$INV_p/match | jq '{c:.error.code, sf:.error.details.shortfalls}'` → `code=="RECEIPT_INCOMPLETE"`, `shortfalls` lists `LP` with `qty_outstanding==50`.

### Step 9 — Approve + GL posting (C12)
- **Goal:** `POST /invoices/{id}/approve` posts balanced GAAP entries (debit Expense by vendor
  category, credit AP Control), moves `MATCHED→APPROVED`, closes the PO — all in one
  transaction; re-approve is a no-op (no duplicate GL).
- **Files:** `app/services/gl_service.py`, extend `app/api/invoices.py`, `tests/test_approve_gl.py`.
- **Validate:** ($INV is `MATCHED` from Step 8)
  - `curl -s -X POST localhost:8000/invoices/$INV/approve | jq '{s:.data.status, gl:.data.gl_entries}'` → status `APPROVED`; **exactly two** entries: debit `5000` `1250.00`, credit `2000` `1250.00` (Σdebits==Σcredits). `curl -s localhost:8000/purchase-orders/$PO | jq -r .data.status` → `CLOSED`.
  - Re-approve `$INV` → `200`, `.meta.noop==true`; GL still exactly two entries (no duplicate posting).
  - **Approve non-MATCHED:** `PO_m=$(mk_po v-acme SKU-1001 5 10.00); curl -s -X POST localhost:8000/purchase-orders/$PO_m/submit >/dev/null; INV_m=$(mk_inv v-acme $PO_m INV-PND 50.00); curl -s -X POST localhost:8000/invoices/$INV_m/approve | jq -r .error.code` → `INVOICE_NOT_MATCHED` (invoice is `PENDING`).
  - **SERVICES → 5100 branch:** `PO_b=$(mk_po v-bright SKU-1001 10 50.00); recv_full $PO_b; INV_b=$(mk_inv v-bright $PO_b INV-B 500.00); curl -s -X POST localhost:8000/invoices/$INV_b/match >/dev/null; curl -s -X POST localhost:8000/invoices/$INV_b/approve | jq '.data.gl_entries'` → debit `5100` `500.00`, credit `2000` `500.00`, balanced; `$PO_b` → `CLOSED`.

### Step 10 — Invariants & red-team consolidation (C13 + C1/C2/C14 AUTO suites)
- **Goal:** The dedicated adversarial test module proving every guardrail, plus cross-cutting
  contract tests. No new endpoints — this hardens and proves the core.
- **Files:** `tests/redteam/test_invariants.py` (R1–R26), `tests/test_envelope_contract.py`
  (built codes ⊆ Appendix A; every **Core** code reachable except the defensive carve-out
  `NO_EXPENSE_ACCOUNT_FOR_CATEGORY`; Stretch `S2`/`S3` codes folded into the equality only as
  those items are built),
  `tests/test_money_property.py`, fix anything the suite surfaces.
- **Validate:**
  - `pytest -m redteam -q` → all pass; each rejection test also asserts **state unchanged** (no partial writes), incl. the mixed valid/invalid multi-line receipt and a hostile `X-Trace-Id`.
  - `pytest -q` → full suite green; coverage of `app/services`, `app/domain` ≈ 100%.
  - Manual smoke: run the C6→C7→C8→C10→C11→C12 curl chain end-to-end; final GL balanced, PO `CLOSED`.

---

# STRETCH STEPS (ascending ambition)

### Step S1 — Vendor AP exposure (S1)
- **Goal:** `GET /vendors/{id}/exposure` → Σ `amount` of the vendor's `APPROVED`-unpaid invoices.
- **Files:** `app/services/exposure_service.py`, extend `app/api/vendors.py`, `tests/test_exposure.py`.
- **Validate:**
  - After approving the `1250.00` invoice: `curl -s localhost:8000/vendors/v-acme/exposure | jq '{ap:.data.outstanding_ap,n:.data.invoice_count}'` → `{"ap":"1250.00","n":1}`.
  - A vendor with no approved invoices → `"0.00"`; unknown vendor → `404 VENDOR_NOT_FOUND`.

### Step S2 — Async credit-limit breach flagging (S2)
- **Goal:** Add `Vendor.credit_limit`/`credit_hold`; on every approval enqueue an open-AP
  recompute; on breach set `credit_hold` + emit `CREDIT_LIMIT_EXCEEDED`; deterministic
  test-mode (inline) so it's assertable without polling.
- **Files:** extend `app/domain/models.py` + `app/seed.py` (credit limits),
  `app/services/credit_service.py`, hook into approve, `tests/test_credit_limit.py`.
- **Validate:**
  - Seed/lower a vendor's `credit_limit` below an approved total, approve past it → `curl -s localhost:8000/vendors/<id> | jq '.data.credit_hold'` → `true` (asserted via inline test-mode/emitted event, not polling).
  - Under the limit → `false`; re-run the recompute → no duplicate flag/event.

### Step S3 — Natural-language agent wrapper (S3)
- **Goal:** `POST /agent/execute` parses an instruction (stubbable parser) and executes it via
  the **same service layer** (no logic duplication); structured result + `meta.parsed_intent`.
- **Files:** `app/services/agent_service.py`, `app/api/agent.py`, `tests/test_agent.py`.
- **Validate:**
  - `curl -s -X POST localhost:8000/agent/execute -H 'content-type: application/json' -d '{"instruction":"Create a PO for 50 units of SKU-9234 from vendor ACME at $12.50/unit"}' | jq '{po:.data.id, intent:.meta.parsed_intent}'` → a PO created (vendor `v-acme`, sku `SKU-9234`, qty 50, unit_cost `12.50`); `parsed_intent` shows the structured action.
  - Ambiguous vendor name → `422 AGENT_RESOLUTION_FAILED` (+ candidates); unsupported instruction → `422 AGENT_UNSUPPORTED_INTENT`.

---

# Requirement coverage (every requirement lands in a step)

| Req | Step | Req | Step |
|---|---|---|---|
| C1 envelope | 1 | C9 PO detail | 4 |
| C2 money | 2 | C10 invoice create | 7 |
| C3 idempotency | 6 | C11 match | 8 |
| C4 seed | 3 | C12 approve/GL | 9 |
| C5 health | 1 | C13 invariants | 2 (primitives) + each endpoint step + 10 (consolidation) |
| C6 PO create | 4 | C14 observability | 1 |
| C7 submit | 5 | S1 exposure | S1 |
| C8 receive | 6 | S2 credit flag | S2 |
| | | S3 agent | S3 |

Dependency order: 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9 → 10, then S1 → S2 → S3 (each stretch
depends only on the core being complete).
