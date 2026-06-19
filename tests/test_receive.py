"""Step 6 (C8): goods receipt — partial/cumulative, qty cap, ambiguity, atomicity."""
from __future__ import annotations

from app.domain.models import GoodsReceipt, PurchaseOrder


def _submitted_two_line_po(client):
    """Create + submit the canonical 2-line PO (SKU-1001 x100, SKU-1002 x10)."""
    body = {
        "vendor_id": "v-acme",
        "line_items": [
            {"sku": "SKU-1001", "qty_ordered": 100, "unit_cost": 10.00},
            {"sku": "SKU-1002", "qty_ordered": 10, "unit_cost": 25.00},
        ],
    }
    po = client.post("/purchase-orders", json=body).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    line_ids = {l["sku"]: l["po_line_id"] for l in po["line_items"]}
    return po["id"], line_ids


def _receive(client, po_id, line_id, qty, key):
    return client.post(
        f"/purchase-orders/{po_id}/receive",
        headers={"Idempotency-Key": key},
        json={"received_by": "jane", "line_items": [{"po_line_id": line_id, "qty_received": qty}]},
    )


def test_partial_then_full_receipt(client):
    po_id, lines = _submitted_two_line_po(client)
    l1, l2 = lines["SKU-1001"], lines["SKU-1002"]

    r = _receive(client, po_id, l1, 90, "r1")
    assert r.status_code == 200
    detail = r.json()["data"]
    assert detail["status"] == "SUBMITTED"
    line1 = next(l for l in detail["line_items"] if l["po_line_id"] == l1)
    assert line1["qty_received"] == 90 and line1["receipt_status"] == "PARTIAL"
    assert detail["outstanding_value"] == "350.00"  # 1250 - 900

    # Finish both lines -> RECEIVED.
    _receive(client, po_id, l1, 10, "r2")
    r = _receive(client, po_id, l2, 10, "r3")
    assert r.json()["data"]["status"] == "RECEIVED"


def test_idempotent_replay_same_key_same_body(client):
    po_id, lines = _submitted_two_line_po(client)
    l1 = lines["SKU-1001"]
    r1 = _receive(client, po_id, l1, 30, "k1")
    r2 = _receive(client, po_id, l1, 30, "k1")  # exact retry
    assert r2.status_code == 200
    assert r2.json()["meta"]["idempotent_replay"] is True
    # Applied once: qty_received is 30, not 60.
    detail = client.get(f"/purchase-orders/{po_id}").json()["data"]
    line1 = next(l for l in detail["line_items"] if l["po_line_id"] == l1)
    assert line1["qty_received"] == 30


def test_receive_without_key_is_required_error(client):
    po_id, lines = _submitted_two_line_po(client)
    r = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "jane", "line_items": [{"po_line_id": lines["SKU-1001"], "qty_received": 5}]},
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_whitespace_only_key_is_treated_as_missing(client):
    # A blank/whitespace key must NOT satisfy the required-key guard (it's morally un-keyed).
    po_id, lines = _submitted_two_line_po(client)
    r = client.post(
        f"/purchase-orders/{po_id}/receive",
        headers={"Idempotency-Key": "   "},
        json={"received_by": "jane", "line_items": [{"po_line_id": lines["SKU-1001"], "qty_received": 5}]},
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_same_key_different_body_conflicts(client):
    po_id, lines = _submitted_two_line_po(client)
    l1 = lines["SKU-1001"]
    _receive(client, po_id, l1, 30, "k1")
    r = _receive(client, po_id, l1, 31, "k1")  # different qty, same key
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_different_keys_accumulate(client):
    po_id, lines = _submitted_two_line_po(client)
    l1 = lines["SKU-1001"]
    _receive(client, po_id, l1, 30, "a")
    _receive(client, po_id, l1, 40, "b")  # distinct key -> a second, real receipt
    detail = client.get(f"/purchase-orders/{po_id}").json()["data"]
    line1 = next(l for l in detail["line_items"] if l["po_line_id"] == l1)
    assert line1["qty_received"] == 70


def test_over_receive_while_submitted_is_qty_error(client):
    po_id, lines = _submitted_two_line_po(client)
    l1 = lines["SKU-1001"]
    _receive(client, po_id, l1, 90, "r1")
    r = _receive(client, po_id, l1, 20, "r2")  # 110 > 100, PO still SUBMITTED (line 2 short)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "QTY_EXCEEDS_ORDERED"
    assert r.json()["error"]["details"]["already_received"] == 90


def test_receive_after_received_is_state_error_but_replay_of_final_is_ok(client):
    po_id, lines = _submitted_two_line_po(client)
    l1, l2 = lines["SKU-1001"], lines["SKU-1002"]
    _receive(client, po_id, l1, 100, "r1")
    _receive(client, po_id, l2, 10, "rfinal")  # PO -> RECEIVED
    # A FRESH receive after RECEIVED is an illegal transition.
    r = _receive(client, po_id, l1, 1, "rnew")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    # But REPLAYING the final receipt (same key+body) returns its original 200, not 409.
    replay = _receive(client, po_id, l2, 10, "rfinal")
    assert replay.status_code == 200
    assert replay.json()["meta"]["idempotent_replay"] is True


def test_receive_on_draft_po_is_state_error(client):
    body = {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 5, "unit_cost": 10.00}]}
    po = client.post("/purchase-orders", json=body).json()["data"]  # DRAFT (not submitted)
    r = _receive(client, po["id"], po["line_items"][0]["po_line_id"], 1, "k1")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"


def test_ambiguous_sku_when_duplicated(client):
    # PO with the same SKU on two lines -> receiving by sku is ambiguous.
    body = {
        "vendor_id": "v-acme",
        "line_items": [
            {"sku": "SKU-1001", "qty_ordered": 5, "unit_cost": 10.00},
            {"sku": "SKU-1001", "qty_ordered": 7, "unit_cost": 10.00},
        ],
    }
    po = client.post("/purchase-orders", json=body).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    r = client.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "k1"},
        json={"received_by": "jane", "line_items": [{"sku": "SKU-1001", "qty_received": 1}]},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "AMBIGUOUS_SKU_LINE"
    assert len(r.json()["error"]["details"]["candidates"]) == 2


def test_receive_by_unique_sku_succeeds(client):
    # A SKU that is unique on the PO may be received by sku (not just po_line_id).
    body = {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 10, "unit_cost": 10.00}]}
    po = client.post("/purchase-orders", json=body).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    r = client.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "k1"},
        json={"received_by": "jane", "line_items": [{"sku": "SKU-1001", "qty_received": 10}]},
    )
    assert r.status_code == 200
    assert r.json()["data"]["status"] == "RECEIVED"


def test_receive_unknown_sku_is_line_not_on_po(client):
    po_id, _ = _submitted_two_line_po(client)
    r = client.post(
        f"/purchase-orders/{po_id}/receive",
        headers={"Idempotency-Key": "k1"},
        json={"received_by": "jane", "line_items": [{"sku": "SKU-NOPE", "qty_received": 1}]},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "LINE_NOT_ON_PO"


def test_line_not_on_po(client):
    po_id, lines = _submitted_two_line_po(client)
    r = client.post(
        f"/purchase-orders/{po_id}/receive",
        headers={"Idempotency-Key": "k1"},
        json={"received_by": "jane", "line_items": [{"po_line_id": "pol-nope", "qty_received": 1}]},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "LINE_NOT_ON_PO"


def test_mixed_multiline_receipt_is_atomic(client):
    # One in-bounds line + one over-receipt line -> whole receipt rejected, NOTHING applied.
    po_id, lines = _submitted_two_line_po(client)
    l1, l2 = lines["SKU-1001"], lines["SKU-1002"]
    r = client.post(
        f"/purchase-orders/{po_id}/receive",
        headers={"Idempotency-Key": "k1"},
        json={
            "received_by": "jane",
            "line_items": [
                {"po_line_id": l1, "qty_received": 50},   # ok
                {"po_line_id": l2, "qty_received": 99},   # 99 > 10 ordered
            ],
        },
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "QTY_EXCEEDS_ORDERED"
    # Nothing persisted: line 1 unchanged, no GoodsReceipt row, PO still SUBMITTED.
    detail = client.get(f"/purchase-orders/{po_id}").json()["data"]
    assert detail["status"] == "SUBMITTED"
    for line in detail["line_items"]:
        assert line["qty_received"] == 0
    with client.app.state.session_factory() as db:
        assert db.query(GoodsReceipt).count() == 0


def test_same_key_across_two_pos_is_independent(client):
    # The resolved PO id is part of the idempotency identity, so one key on two POs is two
    # independent receipts (no replay, no 409).
    po_a, lines_a = _submitted_two_line_po(client)
    po_b, lines_b = _submitted_two_line_po(client)
    ra = _receive(client, po_a, lines_a["SKU-1001"], 10, "shared")
    rb = _receive(client, po_b, lines_b["SKU-1001"], 10, "shared")
    assert ra.status_code == 200 and rb.status_code == 200
    assert rb.json()["meta"].get("idempotent_replay") is None  # not a replay
    for po_id in (po_a, po_b):
        detail = client.get(f"/purchase-orders/{po_id}").json()["data"]
        line1 = next(l for l in detail["line_items"] if l["sku"] == "SKU-1001")
        assert line1["qty_received"] == 10
