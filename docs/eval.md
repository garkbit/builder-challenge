# Eval — Purchase-to-Pay (P2P) API

Status: draft for review · Pairs with `requirements.md`, `architecture.md`, `guardrails.md`

How we **prove** the build is correct and agent-ready. Tests follow each slice (not at the
end). Every adversarial review leaves behind at least one test. Money and state transitions get
the most scrutiny.

---

## 1. Test layers & tools

| Layer | Tool | What it covers |
|---|---|---|
| Unit — domain | `pytest` | `money.py` (quantize, rounding, >2dp reject), `matching.py` (the match rule in isolation), `gl_service.py` (balance), state guards. |
| Property-based | `hypothesis` | Money never loses cents; GL always balances for arbitrary amounts; cumulative receive never exceeds ordered across random receipt sequences. |
| Integration — API | `pytest` + `httpx` ASGI client | Full endpoints through the envelope: happy paths + every guardrail §2 row. |
| Workflow / scenario | `pytest` | End-to-end P2P run (create→submit→receive→invoice→match→approve→[pay/exposure]) as one agent would drive it. |
| Contract | `pytest` | Envelope shape is identical on success & error; error-code enum matches `guardrails.md` §4 exactly. |

Run: `pytest -q` (coverage via `pytest-cov`). Target: every §4 requirement and every §2
guardrail row has a named test. Coverage is a signal, not the goal — correctness of money &
state is.

---

## 2. Requirement → test traceability (core)

| Req | Happy-path test | Adversarial test(s) (from guardrails §2) |
|---|---|---|
| F1 create PO | `test_create_po_draft` | empty lines, neg qty, neg/over-precision cost, unknown vendor, inactive vendor, dup-SKU lines |
| F2 submit | `test_submit_draft_po` | submit missing PO, submit non-DRAFT, re-submit idempotent |
| F3 receive | `test_receive_partial_then_full` | exceed-in-one, **exceed-cumulative**, receive on DRAFT, line-not-in-PO, qty 0/neg, idempotent receipt |
| F4 get PO | `test_get_po_detail_receipt_status` | unknown PO; per-line outstanding correct after partial |
| F5 create invoice | `test_create_invoice_pending` | dup invoice_number/vendor, vendor mismatch, unknown PO, amount ≤0 / >2dp |
| F6 match | `test_match_success_full_receipt` | over-received-value, partial-pending, exact-boundary, under-billing, nothing-received, non-PENDING |
| F7 approve + GL | `test_approve_generates_balanced_gl` | approve unmatched, re-approve, awkward amounts balance, unknown category→fallback |
| V1–V5 | covered above | — |

## 3. Requirement → test traceability (stretch)

| Req | Test |
|---|---|
| S1 exposure | `test_exposure_counts_approved_unpaid`, unknown vendor, zero case |
| S2 pay | `test_pay_reduces_exposure` |
| S3 agent wrapper | `test_agent_parses_and_creates_po`, plus a malformed-instruction rejection |
| S4 credit-limit flag | `test_background_flags_over_limit_invoice` |

---

## 4. Key assertions (the ones that matter)

- **GL balances (I2):** for every approval, `sum(debit) == sum(credit) == amount`, to the cent,
  including property-based amounts in `[0.01, 9_999_999.99]`.
- **No overpayment (I4):** for any received_value `r` and invoice `a`, match passes ⇔
  `a ≤ r` **and** PO fully received; otherwise the documented code is returned.
- **Cumulative receive (I3):** across any random sequence of partial receipts, `qty_received`
  never exceeds `qty_ordered`, and the PO is `RECEIVED` iff every line hit equality.
- **Money fidelity (I1):** round-trip of representative amounts through DTO → service → DB → DTO
  preserves exact 2dp Decimal; `12.999` is rejected, not truncated.
- **Idempotency (I7):** the same mutation with one key applied twice yields one side effect and
  `meta.idempotent_replay=true` on the second.
- **Envelope contract:** success and error responses share the top-level keys; `error.code` is
  always from the §4 catalogue; a meta-test walks `domain/errors.py` vs `guardrails.md` §4 and
  fails on drift.

---

## 5. Agent-readiness evals (beyond unit correctness)

The brief grades agent-friendliness. We add lightweight checks that the interface behaves well
for a machine:

- **Recovery loop is closeable:** a scripted "dumb agent" that, on `PARTIAL_RECEIPT_PENDING`,
  follows `error.hint`/`details` to receive the rest and then succeeds at match — proving the
  error payload carries enough to self-correct.
- **Deterministic shapes:** identical request → byte-stable response (minus ids/timestamps).
- **Tool manifest sanity:** OpenAPI schema generates and every mutation documents its error
  codes (so a LangGraph tool wrapper has accurate contracts).

---

## 6. Manual verification (per slice)

Each slice ships with a copy-pasteable check (curl) added to the `README`. The end-to-end
happy path, runnable against the seeded DB:

```bash
# 1) create a draft PO for an active vendor
curl -sX POST localhost:8000/purchase-orders -H 'content-type: application/json' \
  -d '{"vendor_id":"<ACME>","lines":[{"sku":"SKU-9234","description":"Cement","qty_ordered":50,"unit_cost":"12.50"}]}'
# 2) submit  3) receive (partial then full)  4) get PO detail
curl -sX POST localhost:8000/purchase-orders/<PO>/submit
curl -sX POST localhost:8000/purchase-orders/<PO>/receive -H 'content-type: application/json' \
  -d '{"received_by":"dock-1","lines":[{"line_id":"<L>","qty_received":50}]}'
curl -s   localhost:8000/purchase-orders/<PO>
# 5) invoice  6) match  7) approve -> GL
curl -sX POST localhost:8000/invoices -H 'content-type: application/json' \
  -d '{"vendor_id":"<ACME>","po_id":"<PO>","invoice_number":"INV-1","amount":"625.00"}'
curl -sX POST localhost:8000/invoices/<INV>/match
curl -sX POST localhost:8000/invoices/<INV>/approve
```

Expected: match echoes `received_value=625.00`, variance `0.00`; approve returns two balanced GL
entries (Dr `5010` 625.00 / Cr `2000` 625.00). Negative checks (inactive vendor, over-receive,
partial-match block, approve-before-match) each return the documented `error.code`.

---

## 7. Exit criteria

- Core: all §2 rows green; the end-to-end scenario green; envelope/error-code contract tests
  green; manual curl path verified by hand on a fresh `--reload` server.
- Stretch: each shipped item green in §3.
- No expected business rejection returns 5xx. GL never posts unbalanced. No money path uses float.
