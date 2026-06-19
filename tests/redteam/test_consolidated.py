"""Step 10 (C13): consolidated red-team — full P2P happy path + "no side effect on rejection".

The per-step suites already exercise each invariant's error code (EVALS R1–R26). This module
is the consolidation the EVALS plan calls for: it proves the full Purchase-to-Pay flow works
end to end with a balanced GL, and it pins the cross-cutting guarantee that a *rejected*
financial operation changes NOTHING (GUARDRAILS / CLAUDE.md: state unchanged after rejection).
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.models import GLEntry, Invoice, PurchaseOrder

# Every test in this module is part of the red-team suite (run with `pytest -m redteam`).
pytestmark = pytest.mark.redteam

PO_BODY = {
    "vendor_id": "v-acme",
    "line_items": [
        {"sku": "SKU-1001", "qty_ordered": 100, "unit_cost": 10.00},
        {"sku": "SKU-1002", "qty_ordered": 10, "unit_cost": 25.00},
    ],
}  # fully-received value = 1250.00


def _receive_all(client, po):
    for i, line in enumerate(po["line_items"]):
        client.post(
            f"/purchase-orders/{po['id']}/receive",
            headers={"Idempotency-Key": f"k{i}"},
            json={"received_by": "jane", "line_items": [{"po_line_id": line["po_line_id"], "qty_received": line["qty_ordered"]}]},
        )


def _counts(client):
    with client.app.state.session_factory() as db:
        return db.query(GLEntry).count(), db.query(Invoice).count()


# --------------------------------------------------------------------------------------------
# Full happy path
# --------------------------------------------------------------------------------------------
@pytest.mark.e2e
def test_full_p2p_happy_path_balanced(client):
    po = client.post("/purchase-orders", json=PO_BODY).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    _receive_all(client, po)
    assert client.get(f"/purchase-orders/{po['id']}").json()["data"]["status"] == "RECEIVED"

    inv = client.post(
        "/invoices",
        json={"vendor_id": "v-acme", "po_id": po["id"], "invoice_number": "E2E-1", "amount": 1250.00},
    ).json()["data"]
    assert client.post(f"/invoices/{inv['id']}/match").json()["data"]["status"] == "MATCHED"

    approved = client.post(f"/invoices/{inv['id']}/approve").json()["data"]
    assert approved["status"] == "APPROVED"
    debits = sum(Decimal(e["debit"]) for e in approved["gl_entries"])
    credits = sum(Decimal(e["credit"]) for e in approved["gl_entries"])
    assert debits == credits == Decimal("1250.00")  # the GL balances
    assert client.get(f"/purchase-orders/{po['id']}").json()["data"]["status"] == "CLOSED"


# --------------------------------------------------------------------------------------------
# Rejections leave NO side effect
# --------------------------------------------------------------------------------------------
def _fully_received_po(client):
    po = client.post("/purchase-orders", json=PO_BODY).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    _receive_all(client, po)
    return po


def test_overbill_rejection_writes_no_gl_and_leaves_invoice_pending(client):
    po = _fully_received_po(client)
    inv_id = client.post(
        "/invoices",
        json={"vendor_id": "v-acme", "po_id": po["id"], "invoice_number": "OV", "amount": 9999.00},
    ).json()["data"]["id"]
    gl_before, _ = _counts(client)
    r = client.post(f"/invoices/{inv_id}/match")
    assert r.json()["error"]["code"] == "AMOUNT_EXCEEDS_RECEIVED"
    gl_after, _ = _counts(client)
    assert client.get(f"/invoices/{inv_id}").json()["data"]["status"] == "PENDING"
    assert gl_after == gl_before  # no GL written on a failed match
    assert client.get(f"/purchase-orders/{po['id']}").json()["data"]["status"] == "RECEIVED"  # not CLOSED


def test_approve_unmatched_writes_no_gl(client):
    po = client.post("/purchase-orders", json=PO_BODY).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    inv_id = client.post(
        "/invoices",
        json={"vendor_id": "v-acme", "po_id": po["id"], "invoice_number": "UM", "amount": 1250.00},
    ).json()["data"]["id"]  # PENDING (never matched)
    gl_before, _ = _counts(client)
    r = client.post(f"/invoices/{inv_id}/approve")
    assert r.json()["error"]["code"] == "INVOICE_NOT_MATCHED"
    gl_after, _ = _counts(client)
    assert gl_after == gl_before == 0


def test_over_receive_leaves_qty_unchanged(client):
    po = client.post("/purchase-orders", json=PO_BODY).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    l1 = po["line_items"][0]["po_line_id"]
    r = client.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "x"},
        json={"received_by": "j", "line_items": [{"po_line_id": l1, "qty_received": 101}]},  # > 100
    )
    assert r.json()["error"]["code"] == "QTY_EXCEEDS_ORDERED"
    line = next(l for l in client.get(f"/purchase-orders/{po['id']}").json()["data"]["line_items"] if l["po_line_id"] == l1)
    assert line["qty_received"] == 0  # nothing applied


def test_duplicate_invoice_leaves_single_invoice(client):
    po_a = _fully_received_po(client)
    client.post(
        "/invoices",
        json={"vendor_id": "v-acme", "po_id": po_a["id"], "invoice_number": "DUP", "amount": 1250.00},
    )
    _, inv_before = _counts(client)
    po_b = _fully_received_po(client)
    r = client.post(
        "/invoices",
        json={"vendor_id": "v-acme", "po_id": po_b["id"], "invoice_number": "DUP", "amount": 1250.00},
    )
    assert r.json()["error"]["code"] == "DUPLICATE_INVOICE"
    _, inv_after = _counts(client)
    assert inv_after == inv_before  # the duplicate was not created
