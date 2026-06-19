# Implementation Plan — Purchase-to-Pay (P2P) API

Status: draft for review · Pairs with `requirements.md`, `architecture.md`, `guardrails.md`, `eval.md`

**Scope for this build:** core **F1–F7 + V1–V5**, plus the **agent wrapper (S3)** as the headline
agent-first demo. Exposure (S1), pay (S2), and the async credit-limit flag (S4) are an **optional
tail** — built only if time allows, in that order.

**Method (from `CLAUDE.md`):** vertical slices. Each slice = build → adversarial review →
tests (incl. ≥1 red-team test) → manual curl check → commit. Don't start the next slice until the
current one is green by hand and by test. Correctness-critical logic (match, GL, money) on the
strong model; boilerplate (DTOs, routers, seed) on the fast model.

Legend: each slice lists **Goal · Files · Endpoints · Tests (eval refs) · Guardrails (refs) ·
Manual check · Commit**.

---

## Slice 0 — Foundation / skeleton
**Goal:** a runnable app with the agent-first plumbing in place, before any business logic.
**Files:** `app/main.py`, `app/infra/db.py`, `app/infra/logging.py`, `app/infra/idempotency.py`,
`app/schemas/common.py` (Envelope/ErrorBody/Meta), `app/domain/errors.py` (DomainError + code
catalogue), `app/domain/money.py`, `app/infra/seed.py`, `app/domain/accounts.py`, `app/domain/enums.py`.
**Endpoints:** `GET /healthz`, `GET /` (service descriptor).
**Tests:** envelope shape on success + error; `money.py` quantize/round/>2dp-reject (unit +
hypothesis); error-code enum ↔ `guardrails.md §4` drift test.
**Guardrails:** I1 (money), I6 (transaction helper), §4 catalogue exists in code.
**Manual:** `uvicorn app.main:app --reload`; `curl /healthz` → `{ok:true,...}`; force a
`VALIDATION_ERROR` and confirm the envelope shape.
**Commit:** "skeleton: app factory, envelope, error model, money, seed".

---

## Slice 1 — PO lifecycle (F1–F4)
**Goal:** create → submit → receive (partial + full) → get-with-receipt-status, end to end.
**Files:** `app/domain/models.py` (Vendor, PurchaseOrder, POLineItem, GoodsReceipt[, Line]),
`app/services/po_service.py`, `app/api/purchase_orders.py`, `app/schemas/po.py`, extend `seed.py`.
**Endpoints:** `POST /purchase-orders`, `POST /purchase-orders/{id}/submit`,
`POST /purchase-orders/{id}/receive`, `GET /purchase-orders/{id}`.
**Tests (eval §2):** `test_create_po_draft`, `test_submit_draft_po`,
`test_receive_partial_then_full`, `test_get_po_detail_receipt_status`; adversarial: empty lines,
neg qty/cost, >2dp cost, unknown/inactive vendor, **exceed-cumulative receive**, receive-on-DRAFT,
line-not-in-PO, idempotent receipt.
**Guardrails:** I3 (cumulative ≤ ordered), I5 (state guards), I8 (inactive vendor), I10
(server-owned qty_received); §2.1–2.3.
**Manual:** the create→submit→receive→get curl chain from `eval.md §6`; confirm per-line
`outstanding` and PO flip to `RECEIVED` at equality; confirm over-receive returns
`RECEIVE_EXCEEDS_ORDERED`.
**Commit:** "PO lifecycle: create/submit/receive/get with receipt guardrails".

---

## Slice 2 — Invoice + 3-way match (F5–F6) — financial heart (strong model)
**Goal:** create a PENDING invoice against a PO; run the strict, full-receipt-required match.
**Files:** `app/domain/models.py` (Invoice), `app/services/matching.py` (the rule, isolated),
`app/services/invoice_service.py`, `app/api/invoices.py`, `app/schemas/invoice.py`.
**Endpoints:** `POST /invoices`, `POST /invoices/{id}/match`.
**Match rule:** `received_value = Σ(qty_received × unit_cost)`; pass iff **PO fully received**
(else `PARTIAL_RECEIPT_PENDING`) **and** `amount ≤ received_value` (else
`MATCH_AMOUNT_EXCEEDS_RECEIVED`). Response echoes `received_value`, `invoice_amount`, `variance`.
**Tests (eval §2):** `test_create_invoice_pending`, `test_match_success_full_receipt`;
adversarial: dup invoice_number/vendor, vendor mismatch, unknown PO, amount ≤0/>2dp,
over-received-value, partial-pending, **exact-boundary pass**, under-billing pass,
nothing-received, non-PENDING match; hypothesis: no-overpayment property (I4).
**Guardrails:** I4 (no overpayment), I9 (vendor↔PO coherence), §2.4–2.5; PO is the source of
price truth (invoice only asserts a total).
**Manual:** invoice + match curls; verify partial PO → block, exact → pass with `variance=0.00`.
**Commit:** "invoice + strict 3-way match (block on partial, reject on over)".

---

## Slice 3 — Approve + GL posting (F7) (strong model)
**Goal:** approve a MATCHED invoice; auto-generate **balanced** double-entry GL (Dr Expense /
Cr AP), category-driven expense account.
**Files:** `app/services/gl_service.py`, extend `invoice_service.py`, `app/domain/models.py`
(GLEntry), extend `accounts.py` (category→expense map + fallback `5090`), `app/api/invoices.py`.
**Endpoints:** `POST /invoices/{id}/approve`.
**Tests (eval §2/§4):** `test_approve_generates_balanced_gl`; adversarial: approve-unmatched,
re-approve (no duplicate GL), unknown-category→fallback; hypothesis: GL balances for amounts in
`[0.01, 9_999_999.99]` (I2).
**Guardrails:** I2 (GL balances), V3 (no approve-before-match), §2.6.
**Manual:** approve curl → two entries, Dr `5010`/Cr `2000` equal to amount; approve-before-match
→ `INVOICE_NOT_MATCHED`.
**Commit:** "approve: balanced GL posting (Dr Expense / Cr AP), category-mapped".

---

## Slice 4 — Agent wrapper (S3) — headline agent-first demo
**Goal:** `POST /agent/execute` takes a NL instruction and drives our **own** API via the
service layer (never arbitrary code execution). Deterministic parser first; LLM optional/behind
a flag.
**Files:** `app/api/agent.py`, `app/services/agent_runner.py` (intent parse → validated typed
call → service invocation → envelope).
**Endpoints:** `POST /agent/execute` (e.g. *"Create a PO for 50 units of SKU-9234 from vendor
ACME at $12.50/unit"*).
**Tests (eval §3):** `test_agent_parses_and_creates_po`; malformed/ambiguous instruction →
clean `VALIDATION_ERROR` with a hint; the **recovery-loop eval** from `eval.md §5` (on
`PARTIAL_RECEIPT_PENDING`, follow `hint`/`details` to receive then retry match).
**Guardrails:** §3 (input is data, never code), envelope contract reused.
**Manual:** curl one NL instruction; confirm it creates the same PO the raw endpoint would.
**Commit:** "agent wrapper: NL instruction → validated API calls".

---

## Optional tail (only if time allows, in order)
- **S1 `GET /vendors/{id}/exposure`** — Σ `amount` of `APPROVED`-not-`PAID`; tests: counts,
  unknown vendor, zero case. Commit.
- **S2 `POST /invoices/{id}/pay`** — `APPROVED → PAID` (optional Dr AP / Cr Cash pair); test:
  pay reduces exposure. Commit.
- **S4 async credit-limit flag** — background task flags invoices where vendor open AP >
  `credit_limit`; test: over-limit invoice gets flagged. Commit.

---

## Cross-cutting (carried through every slice)
- Envelope + error codes from day one; no slice invents an out-of-catalogue code.
- Idempotency-Key honoured on every POST as it's added (I7).
- One transaction per request; rollback on any `DomainError` (I6).
- README updated with the new slice's one-line manual check as we go.
- Adversarial review per `guardrails.md §2` before each commit; each surfaced issue → a test.

## Definition of done
- **Core:** F1–F7 + V1–V5 green (test + manual), end-to-end scenario green, envelope/error-code
  contract tests green, README run-in-one-line verified on a fresh server.
- **Headline:** S3 agent wrapper green incl. the recovery-loop eval.
- **Tail:** any shipped S1/S2/S4 individually green.
- No expected business rejection returns 5xx; GL never posts unbalanced; no float in money paths.

## Suggested commit/branch flow
Work on `challenge-2`. Commit after each green slice with the messages above. Open a PR to `main`
when core + agent wrapper are done; tail items can be follow-on commits/PRs.
