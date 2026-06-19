"""Step 7 (C10): create an invoice against a PO."""
from __future__ import annotations


def _submitted_po(client, vendor="v-acme", qty=100, cost=12.50, sku="SKU-1001"):
    body = {"vendor_id": vendor, "line_items": [{"sku": sku, "qty_ordered": qty, "unit_cost": cost}]}
    po = client.post("/purchase-orders", json=body).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    return po["id"]


def _invoice(client, vendor, po_id, number, amount):
    return client.post(
        "/invoices",
        json={"vendor_id": vendor, "po_id": po_id, "invoice_number": number, "amount": amount},
    )


def test_create_invoice_happy_path(client):
    po_id = _submitted_po(client)
    r = _invoice(client, "v-acme", po_id, "INV-1", 1250.00)
    assert r.status_code == 201
    inv = r.json()["data"]
    assert inv["status"] == "PENDING"
    assert inv["amount"] == "1250.00"
    # Read back via GET /invoices/{id}.
    rb = client.get(f"/invoices/{inv['id']}")
    assert rb.status_code == 200
    assert rb.json()["data"]["status"] == "PENDING" and rb.json()["data"]["amount"] == "1250.00"


def test_one_invoice_per_po(client):
    po_id = _submitted_po(client)
    _invoice(client, "v-acme", po_id, "INV-1", 1250.00)
    r = _invoice(client, "v-acme", po_id, "INV-2", 1250.00)  # distinct number, same PO
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "PO_ALREADY_INVOICED"


def test_duplicate_invoice_number_in_isolation(client):
    # Reuse an invoice number on a DIFFERENT (fresh) PO so only the duplicate guard fires.
    po_a = _submitted_po(client)
    _invoice(client, "v-acme", po_a, "INV-1", 100.00)
    po_b = _submitted_po(client)
    r = _invoice(client, "v-acme", po_b, "INV-1", 100.00)  # same (vendor, number)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "DUPLICATE_INVOICE"


def test_duplicate_precedence_over_already_invoiced(client):
    # Collision case: same (vendor, number) AND the PO is already invoiced. Per the spec the
    # DUPLICATE guard wins (checked before PO_ALREADY_INVOICED).
    po_id = _submitted_po(client)
    _invoice(client, "v-acme", po_id, "INV-1", 100.00)
    r = _invoice(client, "v-acme", po_id, "INV-1", 100.00)  # same number, same already-invoiced PO
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "DUPLICATE_INVOICE"


def test_duplicate_guard_is_case_and_whitespace_insensitive(client):
    # A re-sent bill with stray casing/whitespace must not defeat the double-payment guard.
    po_a = _submitted_po(client)
    _invoice(client, "v-acme", po_a, "INV-1", 100.00)
    po_b = _submitted_po(client)
    assert _invoice(client, "v-acme", po_b, "inv-1", 100.00).json()["error"]["code"] == "DUPLICATE_INVOICE"
    po_c = _submitted_po(client)
    assert _invoice(client, "v-acme", po_c, "  INV-1  ", 100.00).json()["error"]["code"] == "DUPLICATE_INVOICE"


def test_blank_invoice_number_rejected(client):
    po_id = _submitted_po(client)
    r = _invoice(client, "v-acme", po_id, "   ", 100.00)  # whitespace-only -> blank after strip
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_vendor_po_mismatch(client):
    po_id = _submitted_po(client, vendor="v-acme")
    r = _invoice(client, "v-global", po_id, "INV-9", 100.00)  # invoice vendor != PO vendor
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VENDOR_PO_MISMATCH"


def test_invoice_against_draft_po_not_invoiceable(client):
    body = {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 1, "unit_cost": 1.00}]}
    po = client.post("/purchase-orders", json=body).json()["data"]  # DRAFT (not submitted)
    r = _invoice(client, "v-acme", po["id"], "INV-D", 1.00)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "PO_NOT_INVOICEABLE"


def test_bad_amount_rejected(client):
    po_id = _submitted_po(client)
    assert _invoice(client, "v-acme", po_id, "INV-A", 0).json()["error"]["code"] == "INVALID_AMOUNT"
    po_id2 = _submitted_po(client)
    assert _invoice(client, "v-acme", po_id2, "INV-B", 1.005).json()["error"]["code"] == "INVALID_AMOUNT"


def test_oversized_amount_is_clean_422(client):
    po_id = _submitted_po(client)
    r = _invoice(client, "v-acme", po_id, "INV-X", int("9" * 40))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_AMOUNT"


def test_boolean_amount_rejected(client):
    po_id = _submitted_po(client)
    r = _invoice(client, "v-acme", po_id, "INV-Bool", True)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_integrity_backstop_translates_to_409_not_500(client, monkeypatch):
    # Force the DB UNIQUE backstop to fire by simulating the concurrency race: blind the
    # code-level dedup check so the colliding INSERT reaches commit. The IntegrityError must
    # surface as a clean 409 DUPLICATE_INVOICE, never a 500.
    po_a = _submitted_po(client)
    _invoice(client, "v-acme", po_a, "RACE-1", 100.00)  # the colliding row really exists

    monkeypatch.setattr("app.services.invoice_service._existing_duplicate_invoice", lambda *a, **k: None)

    po_b = _submitted_po(client)
    r = _invoice(client, "v-acme", po_b, "RACE-1", 100.00)  # same (vendor, number) -> DB UNIQUE
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "DUPLICATE_INVOICE"
    # The second invoice was not persisted (rollback on the failed commit).
    with client.app.state.session_factory() as db:
        from app.domain.models import Invoice

        assert db.query(Invoice).filter(Invoice.po_id == po_b).count() == 0


def test_integrity_violation_discriminator():
    # The backstop must translate ONLY the duplicate-invoice UNIQUE violation, and re-raise
    # unrelated integrity errors (so an FK race is never mislabeled as a duplicate).
    from sqlalchemy.exc import IntegrityError

    from app.services.invoice_service import _is_duplicate_invoice_violation

    def err(msg):
        return IntegrityError("stmt", {}, Exception(msg))

    assert _is_duplicate_invoice_violation(err("UNIQUE constraint failed: invoices.vendor_id, invoices.invoice_number"))
    assert _is_duplicate_invoice_violation(err("duplicate key value violates unique constraint \"uq_vendor_invoice_number\""))
    assert not _is_duplicate_invoice_violation(err("FOREIGN KEY constraint failed"))
    assert not _is_duplicate_invoice_violation(err("UNIQUE constraint failed: skus.sku"))


def test_unknown_po_and_vendor(client):
    po_id = _submitted_po(client)
    assert _invoice(client, "v-acme", "po-nope", "INV-1", 1.00).json()["error"]["code"] == "PO_NOT_FOUND"
    assert _invoice(client, "vendor-nope", po_id, "INV-2", 1.00).json()["error"]["code"] == "VENDOR_NOT_FOUND"


def test_optional_idempotency_key_on_create(client):
    po_id = _submitted_po(client)
    body = {"vendor_id": "v-acme", "po_id": po_id, "invoice_number": "INV-1", "amount": 100.00}
    r1 = client.post("/invoices", headers={"Idempotency-Key": "i1"}, json=body)
    r2 = client.post("/invoices", headers={"Idempotency-Key": "i1"}, json=body)  # exact retry
    assert r1.status_code == 201
    assert r2.json()["meta"]["idempotent_replay"] is True
    # Different body, same key -> conflict.
    body2 = {**body, "amount": 200.00}
    r3 = client.post("/invoices", headers={"Idempotency-Key": "i1"}, json=body2)
    assert r3.status_code == 409 and r3.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
