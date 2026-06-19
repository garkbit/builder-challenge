"""Step 8 (C11): 3-way match — the overpayment control."""
from __future__ import annotations

from app.domain.enums import InvoiceStatus
from app.domain.models import Invoice

# A standard 2-line PO whose fully-received value is 100*10 + 10*25 = 1250.00.
PO_BODY = {
    "vendor_id": "v-acme",
    "line_items": [
        {"sku": "SKU-1001", "qty_ordered": 100, "unit_cost": 10.00},
        {"sku": "SKU-1002", "qty_ordered": 10, "unit_cost": 25.00},
    ],
}


def _fully_received_po(client):
    po = client.post("/purchase-orders", json=PO_BODY).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    for i, line in enumerate(po["line_items"]):
        client.post(
            f"/purchase-orders/{po['id']}/receive",
            headers={"Idempotency-Key": f"k{i}"},
            json={"received_by": "jane", "line_items": [{"po_line_id": line["po_line_id"], "qty_received": line["qty_ordered"]}]},
        )
    return po["id"]


def _invoice(client, po_id, amount, number="INV-1"):
    return client.post(
        "/invoices",
        json={"vendor_id": "v-acme", "po_id": po_id, "invoice_number": number, "amount": amount},
    ).json()["data"]["id"]


def test_exact_match_succeeds(client):
    po_id = _fully_received_po(client)
    inv_id = _invoice(client, po_id, 1250.00)
    r = client.post(f"/invoices/{inv_id}/match")
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "MATCHED"


def test_overbill_is_rejected_and_invoice_stays_pending(client):
    # THE overpayment guard: amount > received value -> reject, no state change.
    po_id = _fully_received_po(client)
    inv_id = _invoice(client, po_id, 1300.00)  # received value is 1250.00
    r = client.post(f"/invoices/{inv_id}/match")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "AMOUNT_EXCEEDS_RECEIVED"
    assert r.json()["error"]["details"]["received_goods_value"] == "1250.00"
    # Unchanged: still PENDING.
    assert client.get(f"/invoices/{inv_id}").json()["data"]["status"] == "PENDING"


def test_underbill_is_rejected(client):
    po_id = _fully_received_po(client)
    inv_id = _invoice(client, po_id, 1200.00)
    r = client.post(f"/invoices/{inv_id}/match")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "AMOUNT_BELOW_RECEIVED"


def test_one_cent_over_is_rejected(client):
    # Boundary: a single cent over must be caught (no tolerance band).
    po_id = _fully_received_po(client)
    inv_id = _invoice(client, po_id, 1250.01)
    assert client.post(f"/invoices/{inv_id}/match").json()["error"]["code"] == "AMOUNT_EXCEEDS_RECEIVED"


def test_partial_receipt_blocks_match_with_shortfalls(client):
    # PO submitted, only line 1 partially received -> match blocked.
    po = client.post("/purchase-orders", json=PO_BODY).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    l1 = po["line_items"][0]
    client.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "k1"},
        json={"received_by": "jane", "line_items": [{"po_line_id": l1["po_line_id"], "qty_received": 50}]},
    )
    inv_id = _invoice(client, po["id"], 1250.00)
    r = client.post(f"/invoices/{inv_id}/match")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "RECEIPT_INCOMPLETE"
    shortfalls = {s["po_line_id"]: s for s in r.json()["error"]["details"]["shortfalls"]}
    assert shortfalls[l1["po_line_id"]]["qty_outstanding"] == 50  # 100 ordered - 50 received
    # line 2 (nothing received) is also short
    assert po["line_items"][1]["po_line_id"] in shortfalls


def test_completeness_is_per_line_not_sum(client):
    # Guard against a refactor that checks total received value instead of per-line: line 2
    # fully received (250), line 1 short at 99 (990) -> received sum 1240. An invoice for
    # exactly 1240.00 must STILL be blocked as RECEIPT_INCOMPLETE (line 1 isn't complete),
    # never matched by the coincidental sum.
    po = client.post("/purchase-orders", json=PO_BODY).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    l1, l2 = po["line_items"][0]["po_line_id"], po["line_items"][1]["po_line_id"]
    client.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "a"},
        json={"received_by": "j", "line_items": [{"po_line_id": l2, "qty_received": 10}]},  # full
    )
    client.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "b"},
        json={"received_by": "j", "line_items": [{"po_line_id": l1, "qty_received": 99}]},  # short
    )
    inv_id = _invoice(client, po["id"], 1240.00)  # == actual received sum (990 + 250)
    r = client.post(f"/invoices/{inv_id}/match")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "RECEIPT_INCOMPLETE"


def test_rematch_is_idempotent_noop(client):
    po_id = _fully_received_po(client)
    inv_id = _invoice(client, po_id, 1250.00)
    client.post(f"/invoices/{inv_id}/match")
    r = client.post(f"/invoices/{inv_id}/match")
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "MATCHED"
    assert r.json()["meta"]["noop"] is True


def test_match_approved_invoice_is_illegal(client):
    po_id = _fully_received_po(client)
    inv_id = _invoice(client, po_id, 1250.00)
    client.post(f"/invoices/{inv_id}/match")
    # Force APPROVED (approve endpoint arrives in Step 9).
    with client.app.state.session_factory() as db:
        inv = db.get(Invoice, inv_id)
        inv.status = InvoiceStatus.APPROVED
        db.commit()
    r = client.post(f"/invoices/{inv_id}/match")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"


def test_match_unknown_invoice_404(client):
    r = client.post("/invoices/inv-nope/match")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "INVOICE_NOT_FOUND"


def test_received_value_accumulates_across_partial_receipts(client):
    # Two partial receipts on line 1 that sum to full, plus line 2 full -> exact match works,
    # proving received value is the SUM of receipts, not a single one.
    po = client.post("/purchase-orders", json=PO_BODY).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    l1, l2 = po["line_items"][0]["po_line_id"], po["line_items"][1]["po_line_id"]
    for key, qty in [("a", 60), ("b", 40)]:  # 60 + 40 = 100 on line 1
        client.post(
            f"/purchase-orders/{po['id']}/receive",
            headers={"Idempotency-Key": key},
            json={"received_by": "jane", "line_items": [{"po_line_id": l1, "qty_received": qty}]},
        )
    client.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "c"},
        json={"received_by": "jane", "line_items": [{"po_line_id": l2, "qty_received": 10}]},
    )
    inv_id = _invoice(client, po["id"], 1250.00)
    assert client.post(f"/invoices/{inv_id}/match").json()["data"]["status"] == "MATCHED"
