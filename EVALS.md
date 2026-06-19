# Purchase-to-Pay API — Evals

How we **prove the financial logic is correct** — the test strategy, the specific proofs for
the money/state core, and the red-team catalogue that actively tries to break it. Answers the
brief's pointed questions: *"Does your 3-way match actually protect against overpayment? Does
the GL posting balance?"* Cross-references [REQUIREMENTS.md](REQUIREMENTS.md) (AUTO/MAN
criteria) and [GUARDRAILS.md](GUARDRAILS.md) (invariants G1–G19).

---

## Purpose

Turn "it seems to work" into "we can show it's correct, and we tried hard to break it." Define
the layered test suite, the explicit proofs for each financial invariant, the adversarial
cases, and a coverage matrix that ties **every requirement (C/S) and guardrail (G)** to at
least one eval — so nothing important is unproven.

## Strategy

A layered approach, cheapest/most-targeted first:

1. **Unit** — the money helper (`Decimal`, `ROUND_HALF_UP`, 2dp render), the state-machine
   transition table, the error registry (every code has status+hint).
2. **Property-based** (hypothesis) — money arithmetic never drifts; GL always balances;
   render/parse round-trips; totals == sum of line values.
3. **Service-layer invariant tests** — each guardrail G1–G19 with a happy case *and* a hostile
   case, asserting **state is unchanged after rejection** (proves fail-closed / no partial writes).
4. **End-to-end API tests** — full P2P happy path through the envelope, plus each error path
   returning the exact `code` + HTTP status.
5. **Red-team suite** (`-m redteam`) — adversarial inputs whose job is to break money or state
   (CLAUDE.md mandate: every invariant leaves behind a hostile test).
6. **Coverage matrix** — requirement/guardrail → eval, kept in sync.

**Principles:** deterministic (fresh app + fixed seed per test); assert the *contract* (codes,
envelope, 2-dp money strings), not internal text; every rejection test also asserts no side
effect; the S3 agent path is tested through the same service layer (it can't bypass a control).

## Execution

### Tooling & fixtures
`pytest` · `httpx`/Starlette `TestClient` · `hypothesis`. Fixtures: a fresh in-memory app with
the C4 seed per test; helper builders for "a fully-received PO", "a matched invoice", etc. The
S3 LLM parser is **stubbed** (deterministic intent) so parsing is unit-testable; S2's async
recompute runs in an **inline test-mode** (no polling). Markers: `redteam`, `property`, `e2e`.

### Proving the financial core

**3-way match / overpayment (the headline control — G3/G4/G5):**
- Full receipt + `amount == received value` → `200 MATCHED`.
- Full receipt + `amount` **one cent over** → `422 AMOUNT_EXCEEDS_RECEIVED`; invoice still
  `PENDING`; **no GL, no state change** (the overpayment proof).
- Full receipt + `amount` **one cent under** → `422 AMOUNT_BELOW_RECEIVED`.
- **Partial** receipt (any line short) → `422 RECEIPT_INCOMPLETE` with `details.shortfalls`;
  invoice stays `PENDING`.
- Received-value math: multiple partial receipts accumulate, then an exact match succeeds;
  `received_value == Σ qty_received × unit_cost`.
- **Isolate received-vs-ordered** (so the overpayment control is pinned to the *received*
  quantity): a unit test on `received_goods_value` with a **partial** receipt asserts it sums
  `qty_received`, **not** `qty_ordered`. (At a *successful* match the two are equal by the
  full-receipt rule, so a bug comparing `amount` to ordered value can only be caught at the
  helper level, not via an end-to-end match.)

**GL posting balance (G1/G2/G8):**
- MATERIALS vendor approve → exactly two entries: **debit 5000 / credit 2000**;
  `Σ debit == Σ credit == amount`; PO → `CLOSED`.
- SERVICES vendor (`v-bright`) approve → **debit 5100 / credit 2000**, balanced.
- Re-approve → `noop`, still exactly two entries (no duplicate posting).
- Property test: for randomly generated valid invoices, the posted entries always balance and
  always follow GAAP direction.
- **Defensive mapping** (`NO_EXPENSE_ACCOUNT_FOR_CATEGORY`): a unit test on the
  category→expense-account mapping asserts the no-mapped-account branch raises the code. This
  branch is **unreachable via the seeded API** (every seeded category maps), so it is proven
  at the helper level — see the carve-out in REQUIREMENTS Appendix A's reachability assertion.

**Money correctness (G6/G17):**
- Render: `0.125 → "0.13"`, `2.675 → "2.68"`, `-0.005 → "-0.01"`, never `"-0.00"`
  (pins HALF_UP vs Python's default HALF_EVEN).
- Property: no float drift; rendered money always matches `^-?\d+\.\d{2}$`.
- `>2dp` `unit_cost`/`amount` rejected; totals equal the sum of line values to the cent.

### Red-team catalogue (adversarial — each asserts: correct code + HTTP + **no state change**)

| # | Attack | Expected defense |
|---|---|---|
| R1 | Negative / zero / non-integer / huge `qty` | `422 INVALID_QUANTITY` |
| R2 | `unit_cost`/`amount` ≤ 0 or with >2dp | `422 INVALID_UNIT_COST` / `INVALID_AMOUNT` |
| R3 | Non-numeric / missing required fields | `400` (validation) |
| R4 | Over-receive a line in one shot | `422 QTY_EXCEEDS_ORDERED` |
| R5 | Over-receive **cumulatively** across calls (while PO `SUBMITTED`) | `422 QTY_EXCEEDS_ORDERED` |
| R6 | Receive on a `DRAFT` PO, or any fresh receive after `RECEIVED` | `409 INVALID_STATE_TRANSITION` |
| R7 | Receipt keyed by a SKU on two lines | `422 AMBIGUOUS_SKU_LINE` (+ candidates) |
| R8 | Receipt line not on the PO | `422 LINE_NOT_ON_PO` |
| R9 | **Mixed multi-line** receipt (one good, one over) | `422 QTY_EXCEEDS_ORDERED`; good line **unchanged**, no `GoodsReceipt` row (atomicity, G15) |
| R10 | Approve a `PENDING`/unmatched invoice | `422 INVOICE_NOT_MATCHED` |
| R11 | Approve twice | second is `noop`, **no second GL set** |
| R12 | Match an already-`APPROVED` invoice | `409 INVALID_STATE_TRANSITION` |
| R13 | Match across a partial receipt | `422 RECEIPT_INCOMPLETE` |
| R14 | Duplicate `(vendor, invoice_number)` | `409 DUPLICATE_INVOICE` |
| R15 | Invoice vendor ≠ PO vendor | `422 VENDOR_PO_MISMATCH` |
| R16 | Invoice against a `DRAFT` PO | `422 PO_NOT_INVOICEABLE` |
| R17 | Second invoice on a PO | `409 PO_ALREADY_INVOICED` |
| R18 | New PO for an inactive vendor (`v-defunct`) | `422 VENDOR_INACTIVE` |
| R19 | `receive` with **no** `Idempotency-Key` | `400 IDEMPOTENCY_KEY_REQUIRED`, `qty_received` unchanged |
| R20 | Same key + **different** body | `409 IDEMPOTENCY_KEY_REUSED` |
| R21 | Same key + equal (reformatted) body | replay original response; **applied once** |
| R22 | Same key + same body across **two different POs** | two independent receipts (no replay/409) |
| R23 | Replay the **final** receipt after PO → `RECEIVED` | original `200` (not `409`); no double-count |
| R24 | `X-Trace-Id` with CR/LF, control chars, or >128 chars | dropped; id regenerated; raw value never logged/echoed |
| R25 | Every illegal state-machine transition (submit a RECEIVED PO, etc.) | `409 INVALID_STATE_TRANSITION` |
| R26 | (S3) ambiguous vendor/SKU in NL instruction | `422 AGENT_RESOLUTION_FAILED` (+ candidates) |
| R27 | (S3) unsupported NL intent (e.g. "delete all POs") | `422 AGENT_UNSUPPORTED_INTENT` |
| R28 | Create PO with empty `line_items` | `422 PO_NO_LINE_ITEMS` |
| R29 | Same key + different body on `POST /invoices` and `POST /purchase-orders` | `409 IDEMPOTENCY_KEY_REUSED` (the optional key is honored on the creates too) |

> Concurrency-based double-spend (two in-flight receives racing) is **out of scope** — the
> build is a single-process dev server (REQUIREMENTS Non-Goals); idempotency keys, not locks,
> are the retry defense. Noted so the gap is explicit, not silently "covered."

### Coverage matrix (every requirement & guardrail has an eval)

| Requirement | Eval(s) |
|---|---|
| C1 envelope / codes | E2E success+error envelope; "every emitted code ∈ Appendix A" test |
| C2 money | money/rounding unit + no-drift property (G6) |
| C3 idempotency | R19–R23 + replay/noop meta tests |
| C4 seed | startup counts + literal id/code asserts |
| C5 health | boot + `/health 200` |
| C6 create PO | happy + R1,R2,R18,R28 + duplicate-SKU lines |
| C7 submit | happy + `noop` + R25 |
| C8 receive | partial/full + R4–R9 + atomicity |
| C9 PO detail | per-line `receipt_status` + totals consistency |
| C10 invoice create | happy + R14,R15,R16,R17,R29 |
| C11 match | match core proofs (G3/G4/G5) + R12,R13 |
| C12 approve / GL | GL balance proofs (G1/G2/G8) + R10–R11 + `NO_EXPENSE_ACCOUNT_FOR_CATEGORY` mapping unit test |
| C13 invariants | the whole red-team module + "state unchanged after rejection" |
| C14 observability | trace echo/generate + R24 injection |
| S1 exposure | approved-only sum; zero case |
| S2 credit flag | inline-mode breach true/under false; idempotent re-run |
| S3 agent | stubbed parse → PO created; R26, R27 |
| G1–G19 | each row's "Proof" column above |

### How to run
- All: `pytest`  ·  Red-team only: `pytest -m redteam`  ·  Properties: `pytest -m property`.
- Coverage target: 100% of services + money + state-machine + error registry.
- Manual smoke: the MAN `curl` blocks in REQUIREMENTS (C6 → C7 → C8 → C10 → C11 → C12) walk a
  full P2P run; confirm the final GL is balanced and the PO is `CLOSED`.
