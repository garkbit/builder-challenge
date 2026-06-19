# Scratch

## 1. Questions

1.1 **General Ledger direction.**

Q: The brief says that when an invoice is approved, you debit the Accounts Payable account and credit the Expense account. Standard accounting does the opposite: it debits Expense and credits Accounts Payable. Which way would you like it?

A: **Standard double-entry** — Debit Expense, Credit AP Control. The brief's literal
text is inverted; we treat that as a deliberate trap and implement the accounting-correct
posting. Documented in guardrails so the divergence from the brief's wording is explicit.

1.2 **Partial receipts.**

Q: When goods have only partly arrived and the invoice is within the value already received, should the match still go through with a flag, or should a partial receipt block the match until everything has been received?

A: **Block.** If any line still has open quantity (qty_received < qty_ordered), the match is
rejected with a machine-readable `PARTIAL_RECEIPT_PENDING` code and a next-action hint telling
the agent to finish receiving first. We diverge from the brief's "flag-and-pass" wording in
favour of the safer hard block.

1.3 **Tolerance band.**

Q: In real accounts-payable systems, an invoice often differs from the purchase order by a small amount — rounding, freight, or a minor agreed price change — so the match allows a small tolerance rather than rejecting every penny of difference. Do you want a tolerance band here, or should the match be strict and reject anything over the received value? (I would default to strict for this build.)

A: **Strict.** Reject if invoice amount exceeds received goods value by any amount. No
tolerance band. Deterministic and easy to test; a configurable tolerance is a noted future
extension, not in scope.

1.4 **Tax and freight.**

Q: Do we want to include things like tax and freight on invoices?

A: **No — single `amount` field.** Invoice carries one total `amount` matched against received
goods value. No separate tax/freight components. Keeps the match and GL logic clean; can be
extended later.

## 2. Decisions

2.1 - Money is always a Decimal, rendered to two decimal places.

2.2 - Every endpoint is built agent-first by default:

- consistent response shapes
- machine-readable error codes
- recovery hints
- idempotent mutations

2.3 - Design docs live in `docs/`: `requirements.md`, `architecture.md`, `guardrails.md`,
`eval.md`. Build against them; keep them current so the work can be resumed in a fresh session.

## 3. Notes / decisions made during the call
