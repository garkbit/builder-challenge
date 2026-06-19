# Purchase-to-Pay (P2P) API

An agent-first Purchase-to-Pay REST API for a building-materials distributor: PO lifecycle →
goods receipt → 3-way invoice match → GL posting. Designed so an **AI agent** is the primary
consumer — consistent response envelope, machine-readable error codes with recovery hints,
typed contracts, idempotent mutations.

Design docs live in [`docs/`](docs/): `requirements.md`, `architecture.md`, `guardrails.md`,
`eval.md`, `implementation-plan.md`.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # if you don't already have the venv
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API comes up on http://localhost:8000. Interactive docs (and the OpenAPI tool manifest an
agent can consume) are at http://localhost:8000/docs and http://localhost:8000/openapi.json.

## Test it

```bash
pytest -q
```

## Response shape

Every endpoint — success or error — returns the same envelope:

```jsonc
{ "ok": true, "data": { /* ... */ }, "error": null,
  "meta": { "request_id": "req_…", "trace_id": null, "idempotent_replay": false } }
```

On failure, `ok` is `false`, `data` is `null`, and `error` carries a stable `code`, a `message`,
an actionable `hint`, structured `details`, and a `retriable` flag.

## Discovery endpoints

```bash
curl -s localhost:8000/vendors    # seeded vendors (ven_acme active, ven_cement inactive)
curl -s localhost:8000/skus       # reference SKU catalogue (incl. SKU-9234 @ 12.50)
```

## Manual checks (Slice 0 — foundation)

```bash
# health -> success envelope
curl -s localhost:8000/healthz
# unknown route -> NOT_FOUND envelope (not HTML)
curl -s localhost:8000/nope
# workflow correlation: pass a trace id and see it echoed in meta + headers
curl -si localhost:8000/healthz -H 'x-trace-id: wf_demo' | grep -i x-trace-id
```

## Manual checks (Slice 1 — PO lifecycle)

```bash
# 1) create a DRAFT PO (capture the returned po id and line id)
curl -s -X POST localhost:8000/purchase-orders -H 'content-type: application/json' \
  -d '{"vendor_id":"ven_acme","lines":[{"sku":"SKU-9234","description":"Portland Cement","qty_ordered":50,"unit_cost":"12.50"}]}'

# 2) submit it (DRAFT -> SUBMITTED)
curl -s -X POST localhost:8000/purchase-orders/<PO_ID>/submit

# 3) partial receipt: 30 of 50 (PO stays SUBMITTED, line shows 20 outstanding)
curl -s -X POST localhost:8000/purchase-orders/<PO_ID>/receive -H 'content-type: application/json' \
  -d '{"received_by":"dock-1","lines":[{"line_id":"<LINE_ID>","qty_received":30}]}'

# 4) full PO detail with per-line receipt status
curl -s localhost:8000/purchase-orders/<PO_ID>

# Guardrails to try:
#  - create against ven_cement   -> 409 VENDOR_INACTIVE
#  - receive 60 of 50            -> 409 RECEIVE_EXCEEDS_ORDERED (hint gives outstanding qty)
#  - submit twice               -> 409 INVALID_STATE
#  - replay a receive with the same Idempotency-Key header -> applied once (meta.idempotent_replay=true)
```

## Manual checks (Slice 2 — invoice + 3-way match)

```bash
# Pre: a fully received PO (do steps 1-3 above, receiving all 50 units). received_value = 625.00

# 5) create a PENDING invoice linked to the PO
curl -s -X POST localhost:8000/invoices -H 'content-type: application/json' \
  -d '{"vendor_id":"ven_acme","po_id":"<PO_ID>","invoice_number":"INV-1","amount":"625.00"}'

# 6) 3-way match -> MATCHED (echoes received_value, variance, fully_received)
curl -s -X POST localhost:8000/invoices/<INVOICE_ID>/match

# Guardrails to try:
#  - amount 700 (> received 625) -> 409 MATCH_AMOUNT_EXCEEDS_RECEIVED (details show variance)
#  - match against a partially received PO -> 409 PARTIAL_RECEIPT_PENDING (retriable; hint says receive then retry)
#  - bill an ACME PO under ven_northwind -> 409 VENDOR_MISMATCH
#  - reuse an invoice_number for the same vendor -> 409 DUPLICATE_INVOICE_NUMBER
```

## Manual checks (Slice 3 — approve + GL posting)

```bash
# Pre: a MATCHED invoice (do steps 1-6 above through match).

# 7) approve -> MATCHED -> APPROVED, auto-posts balanced double-entry GL
curl -s -X POST localhost:8000/invoices/<INVOICE_ID>/approve
#   Dr 5010 Materials Expense 625.00 / Cr 2000 AP Control 625.00
#   gl.total_debit == gl.total_credit == 625.00, gl.balanced == true
#   (Northwind/LUMBER vendor would debit 5020 instead.)

# Guardrails to try:
#  - approve an unmatched (PENDING) invoice -> 409 INVOICE_NOT_MATCHED
#  - approve again after APPROVED          -> 409 INVOICE_NOT_MATCHED (no duplicate GL)

# GET the invoice to see its posted GL entries:
curl -s localhost:8000/invoices/<INVOICE_ID>
```

This completes the **core P2P workflow**: create → submit → receive → invoice → match → approve → GL.
Stretch goals (vendor exposure, pay, NL agent wrapper, async credit-limit flag) come next.
