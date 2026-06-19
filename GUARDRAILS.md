# Purchase-to-Pay API — Guardrails

The safety properties the system must **never** violate, and the points where a production
deployment would put a **human in the loop**. Companion to [REQUIREMENTS.md](REQUIREMENTS.md)
(esp. C13) and `interview_challenge_dev.md` (the "financial logic" the brief grades). Proof
that each guardrail holds lives in [EVALS.md](EVALS.md).

---

## Purpose

Make the non-negotiables explicit and auditable. REQUIREMENTS says what each endpoint does;
this doc states the invariants that cut across all of them — the properties that protect money
and keep the books coherent — plus the human-approval gates this exercise deliberately
automates or omits but a real ERP would not.

## Strategy

- **Fail closed.** On any invariant breach, reject the *whole* operation with a machine
  code; never partially apply (no half-written receipts, no unbalanced GL).
- **Enforce in code, never trust the caller** (CLAUDE.md). Guardrails live in the service
  layer, not in client expectations or the agent's good behavior.
- **Every guardrail is assertable.** Each maps to at least one red-team test in EVALS; an
  invariant we can't test is a liability, not a control.
- **Separate hard invariants from policy gates.** Hard invariants are always machine-enforced.
  Policy gates (§Human-in-the-loop) are where judgment belongs — automated here, human in prod.

## Execution

### Hard invariants (machine-enforced, always)

Each row: the invariant, where it's enforced, the failure code, and how it's proven.

#### Financial integrity
| ID | Invariant | Enforced in | On breach | Proof |
|---|---|---|---|---|
| G1 | **Double-entry balance:** for every approved invoice, Σ debits == Σ credits == `amount` | `gl_service` (C12) | reject approve; no GL written | EVALS GL-balance + property test |
| G2 | **GAAP direction:** approval **debits Expense** (by vendor category), **credits AP Control** (`2000`); never reversed | `gl_service` (C12, SCRATCH 1.1) | n/a (construction) | EVALS posting tests (5000 & 5100) |
| G3 | **Overpayment guard:** `invoice.amount` may never exceed received goods value | `invoice_service` match (C11) | `AMOUNT_EXCEEDS_RECEIVED`; invoice stays `PENDING` | EVALS over-by-1-cent |
| G4 | **Exact match:** `amount` must equal received value (no over, no under) before `MATCHED` | `invoice_service` (C11) | `AMOUNT_EXCEEDS_RECEIVED` / `AMOUNT_BELOW_RECEIVED` | EVALS over/under |
| G5 | **Partial receipt blocks match:** any line `qty_received < qty_ordered` ⇒ no match | `invoice_service` (C11, SCRATCH 1.2) | `RECEIPT_INCOMPLETE` (+ shortfalls) | EVALS partial-blocks |
| G6 | **Money is `Decimal`, 2dp, never float;** rendered as 2-dp string | `domain/money` (C2) | input >2dp → `INVALID_*` | EVALS money/rounding/no-drift |
| G7 | **No duplicate `(vendor, invoice_number)`** (double-payment guard) | `invoice_service` (C10) | `DUPLICATE_INVOICE` | EVALS duplicate |
| G8 | **GL entries immutable** once posted (no edit/delete path) | `gl_service` / no endpoint (C12) | n/a (no mutation surface) | EVALS re-approve → no new entries |
| G9 | **Liability recognized only at approval** (GR/IR accrual deliberately omitted) | design (Non-Goals) | documented limitation | EVALS exposure scope |

#### State & quantity integrity
| ID | Invariant | Enforced in | On breach | Proof |
|---|---|---|---|---|
| G10 | **`qty_received` never exceeds `qty_ordered`** per line, cumulatively | `receipt_service` (C8) | `QTY_EXCEEDS_ORDERED` | EVALS over-receipt (single + cumulative) |
| G11 | **Every state change validated** against the state machine; illegal transitions rejected | `state_machine` + services (C7/C8/C11/C12) | `INVALID_STATE_TRANSITION` (approve: `INVOICE_NOT_MATCHED`) | EVALS transition matrix |
| G12 | **Approve only a `MATCHED` invoice** | `invoice_service` / state machine (precondition); `gl_service` posts only after it holds (C12) | `INVOICE_NOT_MATCHED` | EVALS approve-unmatched |
| G13 | **Inactive vendor cannot get a new PO** | `po_service` (C6) | `VENDOR_INACTIVE` | EVALS inactive-vendor |
| G14 | **Invoice only against a `SUBMITTED`+ PO** | `invoice_service` (C10) | `PO_NOT_INVOICEABLE` | EVALS invoice-on-draft |
| G15 | **Atomicity:** approve (invoice+GL+PO close) and multi-line receive are all-or-nothing | `gl_service`, `receipt_service` (C8/C12) | full rollback, no partial writes | EVALS mixed valid/invalid receipt; approve rollback |
| G16 | **Idempotent mutations:** a retry never double-applies / double-counts / double-posts | `idempotency` + services (C3) | un-keyed `receive` → `400 IDEMPOTENCY_KEY_REQUIRED` (qty unchanged); same key + different body → `409 IDEMPOTENCY_KEY_REUSED`; same key + equal body → verbatim replay (`meta.idempotent_replay`), applied **once** | EVALS idempotency suite (R19–R23) |

#### Input & boundary integrity
| ID | Invariant | Enforced in | On breach | Proof |
|---|---|---|---|---|
| G17 | **Quantities int >0; money >0 and ≤2dp** | Pydantic + `domain/money` (C2/C6/C8/C10) | `INVALID_QUANTITY` / `INVALID_UNIT_COST` / `INVALID_AMOUNT` | EVALS boundary inputs |
| G18 | **`trace_id` sanitized** before it is logged or echoed (no log/header injection) | `observability` (C14) | hostile value dropped, id regenerated | EVALS trace-id injection |
| G19 | **Vendor on invoice == PO's vendor** | `invoice_service` (C10) | `VENDOR_PO_MISMATCH` | EVALS vendor mismatch |

### Enforcement principles
- Guardrails are checked in the **service layer** before any write; the transport layer only
  shapes I/O.
- **Transaction-wrapped** multi-write operations guarantee G15; a raised `AppError` rolls back.
- The **same service path** backs the S3 agent wrapper, so an agent cannot bypass any guardrail
  by going through natural language.
- Each guardrail has a **red-team test** that also asserts *state is unchanged after rejection*.

### Human-in-the-loop (what a production ERP would gate)

These are deliberately automated or omitted for the exercise. In production each is a control
point — most reflect **segregation of duties** (the person who creates a transaction must not
be the one who approves or pays it). Flagged so reviewers see we know where the real risk is.

| ID | Action | Why a human/dual-control belongs here | Status in this build |
|---|---|---|---|
| H1 | **Invoice approval & GL posting** (C12) | Approver must differ from the AP clerk who entered the invoice; large amounts need sign-off and a posting-period check | Auto on successful match |
| H2 | **Match-exception override** (C11) | When a match fails (over/under/incomplete), a buyer/AP manager decides to short-pay, dispute, or accept a price change — judgment, not code | Hard reject (no override path) |
| H3 | **Vendor master changes** | Onboarding, bank/remittance details, `credit_limit`, activate/deactivate are top fraud vectors → maker-checker | Seeded/static; no write endpoint |
| H4 | **Payment release (→ PAID)** | Releasing funds is the highest-risk step; always human- and usually dual-authorized | Out of scope (no payment endpoint) |
| H5 | **GL adjustments / manual journals / reversals** | Corrections to posted, immutable entries need an approved reversing entry, not an edit | No mutation surface; immutable |
| H6 | **Credit-hold release (S2)** | Overriding a credit-limit block is a credit-manager decision | Flag only; release not modeled |
| H7 | **Agent autonomous execution (S3)** | An LLM taking financial/destructive actions should require human confirmation; agent should *draft*, human *commits* | Limited to PO creation (low-risk) |
| H8 | **Duplicate / anomaly disposition** | In prod, a suspected-duplicate or unusual-amount invoice is queued for review, not silently dropped | Hard reject (`DUPLICATE_INVOICE`) |
| H9 | **PO issuance / spend authorization** (C6/C7) | The upstream commitment: requisition→PO approval, budget/limit check, and requisitioner ≠ approver *before* the spend is committed — the first segregation-of-duties gate in P2P | Auto-allowed; no spend limit or approval on create/submit |

> **Design stance:** this build optimizes for a clean, machine-enforceable core. The hard
> invariants (G1–G19) are absolute. The human gates (H1–H9) are the seams where, in
> production, automation hands off to accountable human judgment — collapsing them into
> automatic behavior is a conscious scope decision for the exercise, not an oversight.
