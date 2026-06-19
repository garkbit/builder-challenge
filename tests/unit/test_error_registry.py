"""Step 2: the error registry is well-formed and every code is raisable.

The full "registry exactly matches Appendix A" check lives in Step 10's contract test; here
we assert each spec is internally sound and that AppError accepts every registered code.
"""
from __future__ import annotations

from app.domain.errors import ERROR_REGISTRY, AppError

_VALID_STATUSES = {400, 404, 405, 409, 422, 500}

# A representative set of codes that MUST exist (catches accidental deletion/renames).
_EXPECTED = {
    "VALIDATION_ERROR", "NOT_FOUND", "METHOD_NOT_ALLOWED", "INTERNAL_ERROR",
    "VENDOR_NOT_FOUND", "VENDOR_INACTIVE",
    "PO_NOT_FOUND", "PO_NO_LINE_ITEMS", "INVALID_QUANTITY", "INVALID_UNIT_COST",
    "INVALID_STATE_TRANSITION", "IDEMPOTENCY_KEY_REQUIRED", "IDEMPOTENCY_KEY_REUSED",
    "LINE_NOT_ON_PO", "AMBIGUOUS_SKU_LINE", "QTY_EXCEEDS_ORDERED",
    "INVOICE_NOT_FOUND", "PO_NOT_INVOICEABLE", "VENDOR_PO_MISMATCH",
    "DUPLICATE_INVOICE", "PO_ALREADY_INVOICED", "INVALID_AMOUNT",
    "RECEIPT_INCOMPLETE", "AMOUNT_EXCEEDS_RECEIVED", "AMOUNT_BELOW_RECEIVED",
    "INVOICE_NOT_MATCHED", "NO_EXPENSE_ACCOUNT_FOR_CATEGORY",
    "AGENT_RESOLUTION_FAILED", "AGENT_UNSUPPORTED_INTENT",
}


def test_every_spec_is_well_formed():
    for code, spec in ERROR_REGISTRY.items():
        assert spec.status in _VALID_STATUSES, f"{code} has odd status {spec.status}"
        assert spec.message.strip(), f"{code} has empty message"
        assert spec.hint.strip(), f"{code} has empty hint"


def test_expected_codes_present():
    missing = _EXPECTED - set(ERROR_REGISTRY)
    assert not missing, f"missing error codes: {sorted(missing)}"


def test_every_registered_code_is_raisable():
    for code in ERROR_REGISTRY:
        err = AppError(code, details={"x": 1})
        assert err.code == code
        assert err.spec is ERROR_REGISTRY[code]
