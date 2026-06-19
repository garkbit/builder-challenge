"""Step 3 (C4): deterministic seed + vendor/SKU read endpoints."""
from __future__ import annotations

from app.main import create_app
from app.seed import ACCOUNTS, SKUS, VENDORS


def test_vendors_seeded_and_listed(client):
    r = client.get("/vendors")
    assert r.status_code == 200
    items = r.json()["data"]["items"]
    assert len(items) == len(VENDORS) == 4
    # Stable order by id.
    assert [v["id"] for v in items] == sorted(v["id"] for v in items)
    by_id = {v["id"]: v for v in items}
    # At least one inactive, and an active SERVICES vendor (so the 5100 branch is reachable).
    assert by_id["v-defunct"]["is_active"] is False
    assert by_id["v-bright"]["is_active"] is True and by_id["v-bright"]["category"] == "SERVICES"
    # Money rendered as a 2-dp string.
    assert by_id["v-acme"]["credit_limit"] == "100000.00"


def test_get_vendor_and_404(client):
    r = client.get("/vendors/v-acme")
    assert r.status_code == 200
    assert r.json()["data"]["name"] == "ACME Building Supply"

    r = client.get("/vendors/does-not-exist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "VENDOR_NOT_FOUND"


def test_skus_seeded_and_listed(client):
    r = client.get("/skus")
    assert r.status_code == 200
    items = r.json()["data"]["items"]
    assert len(items) == len(SKUS)
    skus = {s["sku"] for s in items}
    # The SKUs the C6 curl and the S3 sample instruction rely on must exist.
    assert {"SKU-1001", "SKU-1002", "SKU-9234"} <= skus
    assert [s["sku"] for s in items] == sorted(s["sku"] for s in items)  # stable order
    by_sku = {s["sku"]: s for s in items}
    assert by_sku["SKU-9234"]["default_unit_cost"] == "89.99"


def test_seed_is_deterministic_across_app_instances():
    # A fresh app (fresh in-memory DB) must produce the same ids/codes every time.
    c1 = create_app()
    c2 = create_app()
    from fastapi.testclient import TestClient

    ids1 = [v["id"] for v in TestClient(c1).get("/vendors").json()["data"]["items"]]
    ids2 = [v["id"] for v in TestClient(c2).get("/vendors").json()["data"]["items"]]
    assert ids1 == ids2 == ["v-acme", "v-bright", "v-defunct", "v-global"]
    # Account codes are stable too.
    assert {code for code, _, _ in ACCOUNTS} == {"2000", "5000", "5100"}
