"""Step 9 (C12): approve a matched invoice and post balanced GAAP GL entries."""
from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.enums import InvoiceStatus
from app.domain.models import Invoice
from app.main import create_app


def _matched_invoice(client, vendor="v-acme", sku="SKU-1001", qty=100, cost=10.00, number="INV-1"):
    """Create+submit+fully-receive a 1-line PO, invoice it for the received value, match it.
    Returns (invoice_id, po_id, received_value_str)."""
    body = {"vendor_id": vendor, "line_items": [{"sku": sku, "qty_ordered": qty, "unit_cost": cost}]}
    po = client.post("/purchase-orders", json=body).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    line = po["line_items"][0]
    client.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "k1"},
        json={"received_by": "jane", "line_items": [{"po_line_id": line["po_line_id"], "qty_received": qty}]},
    )
    received = str((Decimal(qty) * Decimal(str(cost))).quantize(Decimal("0.01")))
    inv_id = client.post(
        "/invoices",
        json={"vendor_id": vendor, "po_id": po["id"], "invoice_number": number, "amount": float(received)},
    ).json()["data"]["id"]
    client.post(f"/invoices/{inv_id}/match")
    return inv_id, po["id"], received


def _entries_by_account(gl_entries):
    return {e["account_code"]: e for e in gl_entries}


def test_approve_materials_posts_balanced_gaap_entries(client):
    inv_id, po_id, received = _matched_invoice(client, vendor="v-acme")  # MATERIALS -> 5000
    r = client.post(f"/invoices/{inv_id}/approve")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["status"] == "APPROVED"
    gl = _entries_by_account(data["gl_entries"])
    assert len(data["gl_entries"]) == 2
    # GAAP: debit Expense (5000), credit AP Control (2000).
    assert gl["5000"]["debit"] == received and gl["5000"]["credit"] == "0.00"
    assert gl["2000"]["credit"] == received and gl["2000"]["debit"] == "0.00"
    # Balanced: sum debits == sum credits == amount.
    total_debit = sum(Decimal(e["debit"]) for e in data["gl_entries"])
    total_credit = sum(Decimal(e["credit"]) for e in data["gl_entries"])
    assert total_debit == total_credit == Decimal(received)
    # PO is now CLOSED.
    assert client.get(f"/purchase-orders/{po_id}").json()["data"]["status"] == "CLOSED"


def test_approve_services_uses_5100(client):
    inv_id, _, received = _matched_invoice(client, vendor="v-bright", cost=50.00, qty=10, number="INV-B")
    data = client.post(f"/invoices/{inv_id}/approve").json()["data"]
    gl = _entries_by_account(data["gl_entries"])
    assert gl["5100"]["debit"] == received  # SERVICES -> 5100
    assert gl["2000"]["credit"] == received


def test_approve_non_matched_is_rejected(client):
    # A PENDING invoice (created but not matched) cannot be approved.
    body = {"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": 5, "unit_cost": 10.00}]}
    po = client.post("/purchase-orders", json=body).json()["data"]
    client.post(f"/purchase-orders/{po['id']}/submit")
    inv_id = client.post(
        "/invoices",
        json={"vendor_id": "v-acme", "po_id": po["id"], "invoice_number": "INV-P", "amount": 50.00},
    ).json()["data"]["id"]
    r = client.post(f"/invoices/{inv_id}/approve")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "INVOICE_NOT_MATCHED"


def test_reapprove_is_noop_no_duplicate_entries(client):
    inv_id, _, _ = _matched_invoice(client)
    client.post(f"/invoices/{inv_id}/approve")
    r = client.post(f"/invoices/{inv_id}/approve")
    assert r.status_code == 200
    assert r.json()["meta"]["noop"] is True
    assert len(r.json()["data"]["gl_entries"]) == 2  # still exactly two, no duplicate posting


def test_penny_amount_balances(client):
    # Smallest non-zero amount still posts a balanced pair.
    inv_id, _, received = _matched_invoice(client, qty=1, cost=0.01, number="PENNY")
    assert received == "0.01"
    data = client.post(f"/invoices/{inv_id}/approve").json()["data"]
    gl = _entries_by_account(data["gl_entries"])
    assert gl["5000"]["debit"] == "0.01" and gl["2000"]["credit"] == "0.01"


def test_missing_expense_account_is_rejected(client):
    # Defensive (NO_EXPENSE_ACCOUNT_FOR_CATEGORY): if the mapped expense account is missing,
    # approve rejects cleanly and posts nothing. (Documented as proven by a unit-level check.)
    from app.domain.models import Account

    inv_id, _, _ = _matched_invoice(client, vendor="v-acme")  # MATERIALS -> 5000
    with client.app.state.session_factory() as db:
        db.delete(db.get(Account, "5000"))
        db.commit()
    r = client.post(f"/invoices/{inv_id}/approve")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "NO_EXPENSE_ACCOUNT_FOR_CATEGORY"
    with client.app.state.session_factory() as db:
        assert db.get(Invoice, inv_id).status == InvoiceStatus.MATCHED  # unchanged


@pytest.mark.property
@settings(max_examples=30, deadline=None)
@given(qty=st.integers(min_value=1, max_value=50), cents=st.integers(min_value=1, max_value=100_000))
def test_gl_always_balances_property(qty, cents):
    # Property: for any valid amount, approval posts entries that balance and follow GAAP
    # direction (debit expense, credit AP), debit==credit==amount. Fresh app per example.
    unit_cost = str(Decimal(cents) / 100)              # at most 2 dp
    amount = str((Decimal(cents) * qty) / 100)          # qty * unit_cost, at most 2 dp
    c = TestClient(create_app())
    po = c.post(
        "/purchase-orders",
        json={"vendor_id": "v-acme", "line_items": [{"sku": "SKU-1001", "qty_ordered": qty, "unit_cost": unit_cost}]},
    ).json()["data"]
    c.post(f"/purchase-orders/{po['id']}/submit")
    c.post(
        f"/purchase-orders/{po['id']}/receive",
        headers={"Idempotency-Key": "k1"},
        json={"received_by": "j", "line_items": [{"po_line_id": po["line_items"][0]["po_line_id"], "qty_received": qty}]},
    )
    inv_id = c.post(
        "/invoices",
        json={"vendor_id": "v-acme", "po_id": po["id"], "invoice_number": "P", "amount": amount},
    ).json()["data"]["id"]
    assert c.post(f"/invoices/{inv_id}/match").json()["data"]["status"] == "MATCHED"
    gl = c.post(f"/invoices/{inv_id}/approve").json()["data"]["gl_entries"]
    by_acct = {e["account_code"]: e for e in gl}
    total_debit = sum(Decimal(e["debit"]) for e in gl)
    total_credit = sum(Decimal(e["credit"]) for e in gl)
    assert total_debit == total_credit == Decimal(amount)             # balances
    assert by_acct["5000"]["debit"] == str(Decimal(amount).quantize(Decimal("0.01")))  # debit expense
    assert by_acct["2000"]["credit"] == str(Decimal(amount).quantize(Decimal("0.01")))  # credit AP


def test_missing_ap_account_fails_cleanly_no_partial(client):
    # Defensive: if the AP control account is missing, approve must fail with a clean error
    # (not a raw FK 500) and persist nothing — invoice stays MATCHED, no GL entries.
    from app.domain.models import Account

    inv_id, _, _ = _matched_invoice(client)
    with client.app.state.session_factory() as db:
        db.delete(db.get(Account, "2000"))
        db.commit()
    r = client.post(f"/invoices/{inv_id}/approve")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL_ERROR"
    with client.app.state.session_factory() as db:
        inv = db.get(Invoice, inv_id)
        assert inv.status == InvoiceStatus.MATCHED
        assert len(inv.gl_entries) == 0


def test_approve_unknown_invoice_404(client):
    r = client.post("/invoices/inv-nope/approve")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "INVOICE_NOT_FOUND"


def test_gl_entries_immutable_no_edit_surface(client):
    # There is no endpoint to edit/delete a GL entry. Confirm posted entries persist unchanged
    # in the DB after approval (immutability is enforced by absence of a mutation path).
    inv_id, _, received = _matched_invoice(client)
    client.post(f"/invoices/{inv_id}/approve")
    with client.app.state.session_factory() as db:
        inv = db.get(Invoice, inv_id)
        assert inv.status == InvoiceStatus.APPROVED
        assert len(inv.gl_entries) == 2
        assert sum(e.debit for e in inv.gl_entries) == sum(e.credit for e in inv.gl_entries) == Decimal(received)
