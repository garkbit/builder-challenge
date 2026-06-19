"""Step 4 (C6, C9): create a draft PO and read its detail."""
from __future__ import annotations

ACME_TWO_LINES = {
    "vendor_id": "v-acme",
    "line_items": [
        {"sku": "SKU-1001", "qty_ordered": 100, "unit_cost": 10.00},
        {"sku": "SKU-1002", "qty_ordered": 10, "unit_cost": 25.00},
    ],
}


def _create(client, body):
    return client.post("/purchase-orders", json=body)


def test_create_happy_path(client):
    r = _create(client, ACME_TWO_LINES)
    assert r.status_code == 201
    data = r.json()["data"]
    assert data["status"] == "DRAFT"
    assert data["ordered_value"] == "1250.00"  # 100*10 + 10*25
    assert data["received_value"] == "0.00"
    assert data["outstanding_value"] == "1250.00"
    assert len(data["line_items"]) == 2
    # Lines preserved in input order, each with a po_line_id and zero received.
    assert [l["sku"] for l in data["line_items"]] == ["SKU-1001", "SKU-1002"]
    for line in data["line_items"]:
        assert line["po_line_id"]
        assert line["qty_received"] == 0
        assert line["receipt_status"] == "NOT_RECEIVED"
    assert data["line_items"][0]["line_ordered_value"] == "1000.00"


def test_money_is_exact_from_json_number():
    # The float trap: a JSON number 12.50 * 3 must be exactly 37.50, never 37.49999...
    from app.main import create_app
    from fastapi.testclient import TestClient

    c = TestClient(create_app())
    r = c.post(
        "/purchase-orders",
        json={"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 3, "unit_cost": 12.50}]},
    )
    assert r.json()["data"]["line_items"][0]["line_ordered_value"] == "37.50"


def test_inactive_vendor_rejected(client):
    body = {**ACME_TWO_LINES, "vendor_id": "v-defunct"}
    r = _create(client, body)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VENDOR_INACTIVE"


def test_unknown_vendor_rejected(client):
    r = _create(client, {**ACME_TWO_LINES, "vendor_id": "nope"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "VENDOR_NOT_FOUND"


def test_empty_line_items_rejected(client):
    r = _create(client, {"vendor_id": "v-acme", "line_items": []})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "PO_NO_LINE_ITEMS"


def test_non_positive_quantity_rejected(client):
    r = _create(client, {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 0, "unit_cost": 10.00}]})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_QUANTITY"


def test_bad_unit_cost_rejected(client):
    # <= 0
    r = _create(client, {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 1, "unit_cost": 0}]})
    assert r.json()["error"]["code"] == "INVALID_UNIT_COST"
    # more than 2 decimal places
    r = _create(client, {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 1, "unit_cost": 1.005}]})
    assert r.json()["error"]["code"] == "INVALID_UNIT_COST"


def test_duplicate_sku_lines_allowed(client):
    # Two lines with the same SKU are allowed; they become two distinct po_line_ids.
    body = {
        "vendor_id": "v-acme",
        "line_items": [
            {"sku": "SKU-1001", "qty_ordered": 5, "unit_cost": 10.00},
            {"sku": "SKU-1001", "qty_ordered": 7, "unit_cost": 10.00},
        ],
    }
    r = _create(client, body)
    assert r.status_code == 201
    lines = r.json()["data"]["line_items"]
    assert len(lines) == 2
    assert lines[0]["po_line_id"] != lines[1]["po_line_id"]


def test_malformed_body_is_validation_error(client):
    r = client.post("/purchase-orders", content="{not json", headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unknown_field_rejected(client):
    body = {"vendor_id": "v-acme", "surprise": 1, "line_items": [{"sku": "SKU-1001", "qty_ordered": 1, "unit_cost": 10.00}]}
    r = _create(client, body)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_scientific_notation_number_accepted_as_exact_value(client):
    # Decision: a numerically-valid amount in JSON scientific notation (1e3 == 1000) is
    # accepted exactly (the value is unambiguous and correct). Documented behavior.
    r = _create(client, {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 1, "unit_cost": 1e3}]})
    assert r.status_code == 201
    assert r.json()["data"]["line_items"][0]["unit_cost"] == "1000.00"


def test_oversized_unit_cost_is_clean_422_not_500(client):
    # A huge amount must reject with INVALID_UNIT_COST (422), never crash to 500.
    huge = int("9" * 40)
    r = _create(client, {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 1, "unit_cost": huge}]})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_UNIT_COST"


def test_oversized_quantity_is_clean_422_not_500(client):
    r = _create(client, {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 10 ** 30, "unit_cost": 10.00}]})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVALID_QUANTITY"


def test_boolean_quantity_and_cost_rejected(client):
    # JSON true must not silently become quantity 1 or cost 1.00.
    r = _create(client, {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": True, "unit_cost": 10.00}]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    r = _create(client, {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 1, "unit_cost": True}]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_atomic_no_partial_po_on_bad_line(client):
    # Line 1 valid, line 2 invalid -> whole create rejected, NOTHING persisted.
    from app.domain.models import POLineItem, PurchaseOrder

    body = {
        "vendor_id": "v-acme",
        "line_items": [
            {"sku": "SKU-1001", "qty_ordered": 5, "unit_cost": 10.00},
            {"sku": "SKU-1002", "qty_ordered": 0, "unit_cost": 10.00},  # invalid
        ],
    }
    r = _create(client, body)
    assert r.status_code == 422
    with client.app.state.session_factory() as db:
        assert db.query(PurchaseOrder).count() == 0
        assert db.query(POLineItem).count() == 0


def test_get_po_detail_and_404(client):
    po_id = _create(client, ACME_TWO_LINES).json()["data"]["id"]
    r = client.get(f"/purchase-orders/{po_id}")
    assert r.status_code == 200
    assert r.json()["data"]["id"] == po_id

    r = client.get("/purchase-orders/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "PO_NOT_FOUND"
