"""Step 10: helper-level isolation of received_goods_value (EVALS).

This must be a helper-level test: at a *successful* match goods are fully received, so the
received value equals the ordered value and an end-to-end match can't tell the two apart. We
deliberately construct a PARTIAL receipt so received != ordered, then assert the helper sums
qty_received (not qty_ordered) — catching a future bug that compares the invoice to the
ordered value instead of the received value.
"""
from __future__ import annotations

from decimal import Decimal

from app.domain.models import PurchaseOrder
from app.services.invoice_service import received_goods_value


def test_received_value_uses_qty_received_not_ordered(client):
    # 1-line PO: 100 ordered @ 10.00 (ordered value 1000.00); receive only 30 (received 300.00).
    body = {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 100, "unit_cost": 10.00}]}
    po = client.post("/purchase-orders", json=body).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    client.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "k1"},
        json={"received_by": "j", "line_items": [{"po_line_id": po["line_items"][0]["po_line_id"], "qty_received": 30}]},
    )
    with client.app.state.session_factory() as db:
        po_obj = db.get(PurchaseOrder, po["id"])
        value = received_goods_value(po_obj)
    assert value == Decimal("300.00")  # 30 received * 10.00
    assert value != Decimal("1000.00")  # NOT 100 ordered * 10.00
