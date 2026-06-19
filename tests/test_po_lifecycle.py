"""
Integration tests for the PO lifecycle (F1-F4) through the HTTP envelope.

Covers the happy path plus the guardrails from docs/guardrails.md §2.1-2.3: inactive/unknown
vendor, bad line input, the cumulative over-receive money-leak, illegal state transitions,
line-not-in-PO, and idempotent receive.
"""
from __future__ import annotations

ACME = "ven_acme"
CEMENT_INACTIVE = "ven_cement"


def _create_po(client, vendor_id=ACME, sku="SKU-9234", qty=50, unit_cost="12.50"):
    return client.post(
        "/purchase-orders",
        json={
            "vendor_id": vendor_id,
            "lines": [
                {"sku": sku, "description": "Cement", "qty_ordered": qty, "unit_cost": unit_cost}
            ],
        },
    )


def _first_line_id(po_body):
    return po_body["data"]["lines"][0]["id"]


# --- F1 create -------------------------------------------------------------------------

def test_create_po_draft(client):
    resp = _create_po(client)
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["status"] == "DRAFT"
    assert data["id"].startswith("po_")
    line = data["lines"][0]
    assert line["qty_ordered"] == 50
    assert line["qty_received"] == 0
    assert line["qty_outstanding"] == 50
    assert line["unit_cost"] == "12.50"
    assert line["line_ordered_value"] == "625.00"
    assert data["totals"]["ordered_value"] == "625.00"
    assert data["totals"]["received_value"] == "0.00"


def test_create_po_inactive_vendor(client):
    resp = _create_po(client, vendor_id=CEMENT_INACTIVE)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "VENDOR_INACTIVE"


def test_create_po_unknown_vendor(client):
    resp = _create_po(client, vendor_id="ven_nope")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "VENDOR_NOT_FOUND"


def test_create_po_empty_lines(client):
    resp = client.post("/purchase-orders", json={"vendor_id": ACME, "lines": []})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_create_po_zero_qty(client):
    resp = _create_po(client, qty=0)
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_create_po_negative_unit_cost(client):
    resp = _create_po(client, unit_cost="-5.00")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_create_po_over_precision_unit_cost(client):
    resp = _create_po(client, unit_cost="12.999")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


# --- F2 submit -------------------------------------------------------------------------

def test_submit_draft_po(client):
    po = _create_po(client).json()
    resp = client.post(f"/purchase-orders/{po['data']['id']}/submit")
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "SUBMITTED"


def test_submit_twice_is_invalid_state(client):
    po_id = _create_po(client).json()["data"]["id"]
    client.post(f"/purchase-orders/{po_id}/submit")
    resp = client.post(f"/purchase-orders/{po_id}/submit")
    assert resp.status_code == 409
    body = resp.json()
    assert body["error"]["code"] == "INVALID_STATE"
    assert body["error"]["details"]["allowed_from"] == ["DRAFT"]


def test_submit_unknown_po(client):
    resp = client.post("/purchase-orders/po_missing/submit")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "PO_NOT_FOUND"


# --- F3 receive ------------------------------------------------------------------------

def test_receive_partial_then_full(client):
    po = _create_po(client, qty=50).json()
    po_id = po["data"]["id"]
    line_id = _first_line_id(po)
    client.post(f"/purchase-orders/{po_id}/submit")

    # Partial: 30 of 50. PO stays SUBMITTED, line shows outstanding 20.
    r1 = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 30}]},
    )
    assert r1.status_code == 201
    d1 = r1.json()["data"]
    assert d1["status"] == "SUBMITTED"
    assert d1["lines"][0]["qty_received"] == 30
    assert d1["lines"][0]["qty_outstanding"] == 20
    assert d1["totals"]["received_value"] == "375.00"
    assert d1["goods_receipt"]["received_by"] == "dock-1"

    # Remaining 20 -> fully received.
    r2 = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 20}]},
    )
    d2 = r2.json()["data"]
    assert d2["status"] == "RECEIVED"
    assert d2["lines"][0]["qty_outstanding"] == 0
    assert d2["lines"][0]["fully_received"] is True


def test_receive_exceeds_ordered_in_one_shot(client):
    po = _create_po(client, qty=50).json()
    po_id = po["data"]["id"]
    line_id = _first_line_id(po)
    client.post(f"/purchase-orders/{po_id}/submit")
    resp = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 60}]},
    )
    assert resp.status_code == 409
    body = resp.json()
    assert body["error"]["code"] == "RECEIVE_EXCEEDS_ORDERED"
    assert body["error"]["details"]["outstanding"] == 50


def test_receive_exceeds_cumulatively_and_first_receipt_persists(client):
    """The classic off-by-one money leak: 30 + 30 against a 50 line must be rejected."""
    po = _create_po(client, qty=50).json()
    po_id = po["data"]["id"]
    line_id = _first_line_id(po)
    client.post(f"/purchase-orders/{po_id}/submit")

    client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 30}]},
    )
    resp = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 30}]},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "RECEIVE_EXCEEDS_ORDERED"

    # The failed second receipt must not have applied; the first 30 stays put.
    after = client.get(f"/purchase-orders/{po_id}").json()["data"]
    assert after["lines"][0]["qty_received"] == 30
    assert after["status"] == "SUBMITTED"


def test_receive_same_line_twice_in_one_request_is_aggregated(client):
    """Listing a line twice (30 + 30 on a 50 line) is summed and rejected as a whole."""
    po = _create_po(client, qty=50).json()
    po_id = po["data"]["id"]
    line_id = _first_line_id(po)
    client.post(f"/purchase-orders/{po_id}/submit")
    resp = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={
            "received_by": "dock-1",
            "lines": [
                {"line_id": line_id, "qty_received": 30},
                {"line_id": line_id, "qty_received": 30},
            ],
        },
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "RECEIVE_EXCEEDS_ORDERED"


def test_receive_on_draft_is_invalid_state(client):
    po = _create_po(client).json()  # not submitted
    po_id = po["data"]["id"]
    line_id = _first_line_id(po)
    resp = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 1}]},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "INVALID_STATE"


def test_receive_line_not_in_po(client):
    po = _create_po(client).json()
    po_id = po["data"]["id"]
    client.post(f"/purchase-orders/{po_id}/submit")
    resp = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": "pol_bogus", "qty_received": 1}]},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "LINE_NOT_IN_PO"


def test_receive_zero_qty_rejected(client):
    po = _create_po(client).json()
    po_id = po["data"]["id"]
    line_id = _first_line_id(po)
    client.post(f"/purchase-orders/{po_id}/submit")
    resp = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 0}]},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


# --- F4 get ----------------------------------------------------------------------------

def test_get_po_detail(client):
    po = _create_po(client).json()
    resp = client.get(f"/purchase-orders/{po['data']['id']}")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["vendor_name"] == "ACME Building Supply"
    assert data["lines"][0]["sku"] == "SKU-9234"


def test_get_unknown_po(client):
    resp = client.get("/purchase-orders/po_missing")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "PO_NOT_FOUND"


# --- idempotency -----------------------------------------------------------------------

def test_idempotent_receive_does_not_double_apply(client):
    po = _create_po(client, qty=50).json()
    po_id = po["data"]["id"]
    line_id = _first_line_id(po)
    client.post(f"/purchase-orders/{po_id}/submit")

    payload = {"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 30}]}
    headers = {"Idempotency-Key": "rcpt-001"}

    r1 = client.post(f"/purchase-orders/{po_id}/receive", json=payload, headers=headers)
    r2 = client.post(f"/purchase-orders/{po_id}/receive", json=payload, headers=headers)
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r2.json()["meta"]["idempotent_replay"] is True

    # Applied once: still 30, not 60.
    after = client.get(f"/purchase-orders/{po_id}").json()["data"]
    assert after["lines"][0]["qty_received"] == 30


def test_idempotency_key_conflict_on_different_body(client):
    po = _create_po(client, qty=50).json()
    po_id = po["data"]["id"]
    line_id = _first_line_id(po)
    client.post(f"/purchase-orders/{po_id}/submit")

    headers = {"Idempotency-Key": "rcpt-002"}
    client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 10}]},
        headers=headers,
    )
    resp = client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": 20}]},
        headers=headers,
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"
