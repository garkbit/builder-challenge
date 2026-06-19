"""
Integration tests for approve + GL posting (F7) through the envelope.
Covers guardrails §2.6: balanced posting, category-driven expense account, approve-before-match
reject, no duplicate GL on re-approve, idempotent approve.
"""
from __future__ import annotations

ACME = "ven_acme"          # category MATERIALS -> expense account 5010
NORTHWIND = "ven_northwind"  # category LUMBER    -> expense account 5020


def _matched_invoice(client, vendor_id=ACME, qty=50, unit_cost="12.50", number="INV-1"):
    """Drive a PO to fully received, create an invoice for the full value, and match it."""
    po = client.post(
        "/purchase-orders",
        json={
            "vendor_id": vendor_id,
            "lines": [{"sku": "SKU-9234", "description": "Cement", "qty_ordered": qty, "unit_cost": unit_cost}],
        },
    ).json()["data"]
    po_id, line_id = po["id"], po["lines"][0]["id"]
    client.post(f"/purchase-orders/{po_id}/submit")
    client.post(
        f"/purchase-orders/{po_id}/receive",
        json={"received_by": "dock-1", "lines": [{"line_id": line_id, "qty_received": qty}]},
    )
    received_value = po["lines"][0]["unit_cost"]  # not used directly; amount computed below
    amount = f"{qty * float(unit_cost):.2f}"
    inv = client.post(
        "/invoices",
        json={"vendor_id": vendor_id, "po_id": po_id, "invoice_number": number, "amount": amount},
    ).json()["data"]
    client.post(f"/invoices/{inv['id']}/match")
    return inv["id"], amount


def test_approve_generates_balanced_gl(client):
    inv_id, amount = _matched_invoice(client)  # 50 * 12.50 = 625.00, ACME -> MATERIALS
    resp = client.post(f"/invoices/{inv_id}/approve")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["invoice"]["status"] == "APPROVED"

    gl = data["gl"]
    assert gl["balanced"] is True
    assert gl["total_debit"] == "625.00"
    assert gl["total_credit"] == "625.00"
    assert gl["total_debit"] == gl["total_credit"] == amount

    by_account = {e["account_code"]: e for e in gl["entries"]}
    # Debit the expense account (5010 Materials), credit AP Control (2000).
    assert by_account["5010"]["debit"] == "625.00"
    assert by_account["5010"]["credit"] == "0.00"
    assert by_account["2000"]["credit"] == "625.00"
    assert by_account["2000"]["debit"] == "0.00"


def test_approve_lumber_vendor_uses_5020(client):
    inv_id, _ = _matched_invoice(client, vendor_id=NORTHWIND)
    gl = client.post(f"/invoices/{inv_id}/approve").json()["data"]["gl"]
    accounts = {e["account_code"] for e in gl["entries"]}
    assert "5020" in accounts  # Lumber expense
    assert "2000" in accounts  # AP Control


def test_approve_before_match_is_rejected(client):
    # Create an invoice but never match it.
    po = client.post(
        "/purchase-orders",
        json={"vendor_id": ACME, "lines": [{"sku": "SKU-9234", "description": "Cement", "qty_ordered": 10, "unit_cost": "12.50"}]},
    ).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    inv = client.post(
        "/invoices",
        json={"vendor_id": ACME, "po_id": po["id"], "invoice_number": "INV-NM", "amount": "10.00"},
    ).json()["data"]

    resp = client.post(f"/invoices/{inv['id']}/approve")
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "INVOICE_NOT_MATCHED"


def test_approve_unknown_invoice(client):
    resp = client.post("/invoices/inv_missing/approve")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "INVOICE_NOT_FOUND"


def test_double_approve_creates_no_duplicate_gl(client):
    inv_id, _ = _matched_invoice(client)
    client.post(f"/invoices/{inv_id}/approve")
    second = client.post(f"/invoices/{inv_id}/approve")
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "INVOICE_NOT_MATCHED"  # already APPROVED, not MATCHED

    # Still exactly two GL entries.
    invoice = client.get(f"/invoices/{inv_id}").json()["data"]
    assert len(invoice["gl_entries"]) == 2


def test_approve_idempotent_replay(client):
    inv_id, _ = _matched_invoice(client)
    headers = {"Idempotency-Key": "approve-001"}
    r1 = client.post(f"/invoices/{inv_id}/approve", headers=headers)
    r2 = client.post(f"/invoices/{inv_id}/approve", headers=headers)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json()["meta"]["idempotent_replay"] is True
    # Replay did not post a second set of entries.
    invoice = client.get(f"/invoices/{inv_id}").json()["data"]
    assert len(invoice["gl_entries"]) == 2


def test_get_invoice_shows_gl_after_approve(client):
    inv_id, _ = _matched_invoice(client)
    before = client.get(f"/invoices/{inv_id}").json()["data"]
    assert before["gl_entries"] == []
    client.post(f"/invoices/{inv_id}/approve")
    after = client.get(f"/invoices/{inv_id}").json()["data"]
    assert len(after["gl_entries"]) == 2
