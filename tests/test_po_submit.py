"""Step 5 (C7): submit a purchase order."""
from __future__ import annotations

from app.domain.enums import POStatus
from app.domain.models import PurchaseOrder


def _draft_po(client):
    body = {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 10, "unit_cost": 10.00}]}
    return client.post("/purchase-orders", json=body).json()["data"]["id"]


def test_submit_draft_moves_to_submitted(client):
    po_id = _draft_po(client)
    r = client.post(f"/purchase-orders/{po_id}/submit")
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "SUBMITTED"
    assert r.json()["meta"].get("noop") is None  # a real transition, not a no-op


def test_resubmit_is_idempotent_noop(client):
    po_id = _draft_po(client)
    client.post(f"/purchase-orders/{po_id}/submit")
    r = client.post(f"/purchase-orders/{po_id}/submit")
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "SUBMITTED"
    assert r.json()["meta"]["noop"] is True


def test_submit_unknown_po_404(client):
    r = client.post("/purchase-orders/nope/submit")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "PO_NOT_FOUND"


def test_submit_received_po_is_illegal_transition(client):
    po_id = _draft_po(client)
    # Force the PO into RECEIVED directly (receive endpoint arrives in Step 6).
    with client.app.state.session_factory() as db:
        po = db.get(PurchaseOrder, po_id)
        po.status = POStatus.RECEIVED
        db.commit()
    r = client.post(f"/purchase-orders/{po_id}/submit")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    assert r.json()["error"]["details"]["current_status"] == "RECEIVED"


def test_submit_closed_po_is_illegal_transition(client):
    # CLOSED is the other terminal state; pin it so a future PO_TRANSITIONS edit can't
    # silently allow reopening a closed PO. Also assert the error envelope is intact.
    po_id = _draft_po(client)
    with client.app.state.session_factory() as db:
        po = db.get(PurchaseOrder, po_id)
        po.status = POStatus.CLOSED
        db.commit()
    r = client.post(f"/purchase-orders/{po_id}/submit")
    assert r.status_code == 409
    body = r.json()
    assert body["error"]["code"] == "INVALID_STATE_TRANSITION"
    assert body["error"]["details"]["current_status"] == "CLOSED"
    assert body["error"]["details"]["allowed"] == []  # CLOSED is terminal
    assert body["meta"]["trace_id"]  # envelope intact on the error path
