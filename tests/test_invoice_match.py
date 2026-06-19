"""
Integration tests for invoice creation and the 3-way match (F5-F6) through the envelope.
Covers guardrails §2.4-2.5, including the strict over-value reject, the partial-receipt block,
the exact-boundary pass, under-billing, and the retriable recovery loop.
"""
from __future__ import annotations

ACME = "ven_acme"
NORTHWIND = "ven_northwind"


def _make_po(client, vendor_id=ACME, sku="SKU-9234", qty=50, unit_cost="12.50"):
    """Create + submit a PO; return (po_id, line_id). Ordered value = qty * unit_cost."""
    po = client.post(
        "/purchase-orders",
        json={
            "vendor_id": vendor_id,
            "lines": [{"sku": sku, "description": "Cement", "qty_ordered": qty, "unit_cost": unit_cost}],
        },
    ).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    return po["id"], po["lines"][0]["id"]


def _receive(client, po_id, line_id, qty):
    return client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": qty}]},
    )


def _fully_received_po(client, vendor_id=ACME, qty=50, unit_cost="12.50"):
    po_id, line_id = _make_po(client, vendor_id=vendor_id, qty=qty, unit_cost=unit_cost)
    _receive(client, po_id, line_id, qty)
    return po_id, line_id


def _create_invoice(client, po_id, vendor_id=ACME, number="INV-1", amount="625.00"):
    return client.post(
        "/invoices",
        json={"vendor_id": vendor_id, "po_id": po_id, "invoice_number": number, "amount": amount},
    )


# --- F5 create invoice -----------------------------------------------------------------

def test_create_invoice_pending(client):
    po_id, _ = _fully_received_po(client)
    resp = _create_invoice(client, po_id)
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["status"] == "PENDING"
    assert data["id"].startswith("inv_")
    assert data["amount"] == "625.00"


def test_create_invoice_unknown_po(client):
    resp = _create_invoice(client, "po_missing")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "PO_NOT_FOUND"


def test_create_invoice_unknown_vendor(client):
    po_id, _ = _fully_received_po(client)
    resp = _create_invoice(client, po_id, vendor_id="ven_missing")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "VENDOR_NOT_FOUND"


def test_create_invoice_vendor_mismatch(client):
    # PO belongs to ACME; bill it under Northwind -> mismatch.
    po_id, _ = _fully_received_po(client, vendor_id=ACME)
    resp = _create_invoice(client, po_id, vendor_id=NORTHWIND)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "VENDOR_MISMATCH"


def test_create_invoice_duplicate_number_same_vendor(client):
    po_id, _ = _fully_received_po(client)
    _create_invoice(client, po_id, number="DUP-1")
    resp = _create_invoice(client, po_id, number="DUP-1")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "DUPLICATE_INVOICE_NUMBER"


def test_same_invoice_number_different_vendor_is_allowed(client):
    acme_po, _ = _fully_received_po(client, vendor_id=ACME)
    nw_po, _ = _fully_received_po(client, vendor_id=NORTHWIND)
    assert _create_invoice(client, acme_po, vendor_id=ACME, number="SHARED").status_code == 201
    assert _create_invoice(client, nw_po, vendor_id=NORTHWIND, number="SHARED").status_code == 201


def test_create_invoice_amount_zero_rejected(client):
    po_id, _ = _fully_received_po(client)
    resp = _create_invoice(client, po_id, amount="0.00")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_create_invoice_amount_over_precision_rejected(client):
    po_id, _ = _fully_received_po(client)
    resp = _create_invoice(client, po_id, amount="625.123")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


# --- F6 match --------------------------------------------------------------------------

def test_match_success_exact_boundary(client):
    po_id, _ = _fully_received_po(client)  # received_value = 625.00
    inv = _create_invoice(client, po_id, amount="625.00").json()["data"]
    resp = client.post(f"/invoices/{inv['id']}/match")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["invoice"]["status"] == "MATCHED"
    assert data["match"]["received_value"] == "625.00"
    assert data["match"]["variance"] == "0.00"
    assert data["match"]["fully_received"] is True


def test_match_under_billing_passes_with_positive_variance(client):
    po_id, _ = _fully_received_po(client)  # received_value = 625.00
    inv = _create_invoice(client, po_id, amount="600.00").json()["data"]
    data = client.post(f"/invoices/{inv['id']}/match").json()["data"]
    assert data["invoice"]["status"] == "MATCHED"
    assert data["match"]["variance"] == "25.00"


def test_match_exceeds_received_is_rejected(client):
    po_id, _ = _fully_received_po(client)  # received_value = 625.00
    inv = _create_invoice(client, po_id, amount="700.00").json()["data"]
    resp = client.post(f"/invoices/{inv['id']}/match")
    assert resp.status_code == 409
    err = resp.json()["error"]
    assert err["code"] == "MATCH_AMOUNT_EXCEEDS_RECEIVED"
    assert err["details"]["received_value"] == "625.00"
    assert err["details"]["variance"] == "75.00"
    # Failed match leaves the invoice PENDING (not a state change).
    assert client.get(f"/invoices/{inv['id']}").json()["data"]["status"] == "PENDING"


def test_match_partial_receipt_pending_blocks(client):
    po_id, line_id = _make_po(client, qty=50)
    _receive(client, po_id, line_id, 30)  # only 30 of 50
    inv = _create_invoice(client, po_id, amount="300.00").json()["data"]
    resp = client.post(f"/invoices/{inv['id']}/match")
    assert resp.status_code == 409
    err = resp.json()["error"]
    assert err["code"] == "PARTIAL_RECEIPT_PENDING"
    assert err["retriable"] is True
    assert err["details"]["outstanding"][0]["outstanding"] == 20


def test_match_nothing_received_blocks(client):
    po_id, _ = _make_po(client, qty=50)  # submitted, nothing received
    inv = _create_invoice(client, po_id, amount="10.00").json()["data"]
    resp = client.post(f"/invoices/{inv['id']}/match")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "PARTIAL_RECEIPT_PENDING"


def test_match_already_matched_is_not_matchable(client):
    po_id, _ = _fully_received_po(client)
    inv = _create_invoice(client, po_id, amount="625.00").json()["data"]
    client.post(f"/invoices/{inv['id']}/match")
    resp = client.post(f"/invoices/{inv['id']}/match")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "INVOICE_NOT_MATCHABLE"


def test_match_unknown_invoice(client):
    resp = client.post("/invoices/inv_missing/match")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "INVOICE_NOT_FOUND"


def test_recovery_loop_partial_then_receive_then_match(client):
    """A blocked match becomes matchable once the outstanding goods are received (retriable)."""
    po_id, line_id = _make_po(client, qty=50)
    _receive(client, po_id, line_id, 30)
    inv = _create_invoice(client, po_id, amount="625.00").json()["data"]

    blocked = client.post(f"/invoices/{inv['id']}/match").json()["error"]
    assert blocked["code"] == "PARTIAL_RECEIPT_PENDING"

    # Follow the recovery: receive the rest, then retry.
    outstanding = blocked["details"]["outstanding"][0]["outstanding"]
    _receive(client, po_id, line_id, outstanding)
    retried = client.post(f"/invoices/{inv['id']}/match")
    assert retried.status_code == 200
    assert retried.json()["data"]["invoice"]["status"] == "MATCHED"


def test_match_idempotent_replay(client):
    po_id, _ = _fully_received_po(client)
    inv = _create_invoice(client, po_id, amount="625.00").json()["data"]
    headers = {"Idempotency-Key": "match-001"}
    r1 = client.post(f"/invoices/{inv['id']}/match", headers=headers)
    r2 = client.post(f"/invoices/{inv['id']}/match", headers=headers)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json()["meta"]["idempotent_replay"] is True
