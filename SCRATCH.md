# Scratch

## 1. Questions

1.1 **General Ledger direction.**

Q: The brief says that when an invoice is approved, you debit the Accounts Payable account and credit the Expense account. Standard accounting does the opposite: it debits Expense and credits Accounts Payable. Which way would you like it?

A:

1.2 **Partial receipts.**

Q: When goods have only partly arrived and the invoice is within the value already received, should the match still go through with a flag, or should a partial receipt block the match until everything has been received?

A:

1.3 **Tolerance band.**

Q: In real accounts-payable systems, an invoice often differs from the purchase order by a small amount — rounding, freight, or a minor agreed price change — so the match allows a small tolerance rather than rejecting every penny of difference. Do you want a tolerance band here, or should the match be strict and reject anything over the received value? (I would default to strict for this build.)

A:

1.4 **Tax and freight.**

Q: Do we want to include things like tax and freight on invoices?

A:

## 2. Decisions

2.1 - Money is always a Decimal, rendered to two decimal places.

2.2 - Every endpoint is built agent-first by default:

- consistent response shapes
- machine-readable error codes
- recovery hints
- idempotent mutations

## 3. Notes / decisions made during the call
