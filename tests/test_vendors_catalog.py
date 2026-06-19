"""Discovery endpoints: vendors and the SKU catalogue."""
from __future__ import annotations


def test_list_vendors_includes_seeded(client):
    body = client.get("/vendors").json()
    assert body["ok"] is True
    ids = {v["id"] for v in body["data"]["vendors"]}
    assert {"ven_acme", "ven_northwind", "ven_cement"} <= ids
    # Money rendered as a fixed 2dp string, never a float.
    acme = next(v for v in body["data"]["vendors"] if v["id"] == "ven_acme")
    assert acme["credit_limit"] == "50000.00"
    assert acme["is_active"] is True


def test_get_vendor_not_found(client):
    resp = client.get("/vendors/ven_missing")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "VENDOR_NOT_FOUND"


def test_list_skus(client):
    body = client.get("/skus").json()
    skus = {s["sku"] for s in body["data"]["skus"]}
    assert "SKU-9234" in skus
    cement = next(s for s in body["data"]["skus"] if s["sku"] == "SKU-9234")
    assert cement["unit_cost"] == "12.50"
