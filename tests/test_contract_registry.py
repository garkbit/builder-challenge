"""Step 10 (C1 / Appendix A): the error-code registry IS the documented contract.

C1 promises that every code the service can emit appears in Appendix A (and vice versa).
Two halves give that guarantee:
  - The ``AppError`` constructor refuses to raise a code that isn't in ``ERROR_REGISTRY``
    (so the *built surface* can only ever emit registered codes — tested in Step 1/2).
  - This test pins ``ERROR_REGISTRY`` to exactly the Appendix A HTTP codes, so the registry
    can't drift from the documented contract in either direction.

``CREDIT_LIMIT_EXCEEDED`` is intentionally excluded: Appendix A marks it as an event/log
signal (emitted by the S2 background task), not an HTTP error with a status.
"""
from __future__ import annotations

from app.domain.errors import ERROR_REGISTRY

# Every HTTP error code documented in REQUIREMENTS.md Appendix A (transport + Core + the two
# Stretch S3 codes). Kept here as the canonical list the implementation must match exactly.
APPENDIX_A_HTTP_CODES = {
    # transport (C1)
    "VALIDATION_ERROR", "NOT_FOUND", "METHOD_NOT_ALLOWED", "INTERNAL_ERROR",
    # vendor
    "VENDOR_NOT_FOUND", "VENDOR_INACTIVE",
    # purchase order
    "PO_NOT_FOUND", "PO_NO_LINE_ITEMS", "INVALID_QUANTITY", "INVALID_UNIT_COST",
    "INVALID_STATE_TRANSITION",
    # goods receipt
    "IDEMPOTENCY_KEY_REQUIRED", "IDEMPOTENCY_KEY_REUSED", "LINE_NOT_ON_PO",
    "AMBIGUOUS_SKU_LINE", "QTY_EXCEEDS_ORDERED",
    # invoice
    "INVOICE_NOT_FOUND", "PO_NOT_INVOICEABLE", "VENDOR_PO_MISMATCH", "DUPLICATE_INVOICE",
    "PO_ALREADY_INVOICED", "INVALID_AMOUNT",
    # 3-way match
    "RECEIPT_INCOMPLETE", "AMOUNT_EXCEEDS_RECEIVED", "AMOUNT_BELOW_RECEIVED",
    # GL / approve
    "INVOICE_NOT_MATCHED", "NO_EXPENSE_ACCOUNT_FOR_CATEGORY",
    # stretch (S3)
    "AGENT_RESOLUTION_FAILED", "AGENT_UNSUPPORTED_INTENT",
}


def test_registry_matches_appendix_a_exactly():
    registry = set(ERROR_REGISTRY)
    missing_from_registry = APPENDIX_A_HTTP_CODES - registry
    extra_in_registry = registry - APPENDIX_A_HTTP_CODES
    assert not missing_from_registry, f"documented but not implemented: {sorted(missing_from_registry)}"
    assert not extra_in_registry, f"implemented but not documented in Appendix A: {sorted(extra_in_registry)}"


def test_credit_limit_exceeded_is_not_an_http_error():
    # It's an event/log signal (S2), so it must NOT be in the HTTP error registry.
    assert "CREDIT_LIMIT_EXCEEDED" not in ERROR_REGISTRY
