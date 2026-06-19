"""
Domain errors — the single source of truth for every machine-readable error code.

Design notes for the agent-first contract:
- Every expected business rejection is a `DomainError` subclass with a stable `code`,
  an HTTP status, a `retriable` flag, a human `message`, an actionable `hint`, and a
  structured `details` payload. An agent branches on `code`, recovers using `hint` +
  `details`, and uses `retriable` to decide whether retrying unchanged could ever work.
- The `ErrorCode` enum below is mirrored in `docs/guardrails.md` §4. A test
  (`tests/test_error_catalogue.py`) fails if the two ever drift apart.
- Only genuine bugs become 500s (`InternalError`); they never leak internals.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Iterable, Optional

from app.domain.money import format_money
from decimal import Decimal


class ErrorCode(str, Enum):
    """Stable, machine-readable error codes. Keep in sync with docs/guardrails.md §4."""

    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    VENDOR_NOT_FOUND = "VENDOR_NOT_FOUND"
    VENDOR_INACTIVE = "VENDOR_INACTIVE"
    PO_NOT_FOUND = "PO_NOT_FOUND"
    INVOICE_NOT_FOUND = "INVOICE_NOT_FOUND"
    INVALID_STATE = "INVALID_STATE"
    RECEIVE_EXCEEDS_ORDERED = "RECEIVE_EXCEEDS_ORDERED"
    LINE_NOT_IN_PO = "LINE_NOT_IN_PO"
    DUPLICATE_INVOICE_NUMBER = "DUPLICATE_INVOICE_NUMBER"
    VENDOR_MISMATCH = "VENDOR_MISMATCH"
    PARTIAL_RECEIPT_PENDING = "PARTIAL_RECEIPT_PENDING"
    MATCH_AMOUNT_EXCEEDS_RECEIVED = "MATCH_AMOUNT_EXCEEDS_RECEIVED"
    INVOICE_NOT_MATCHABLE = "INVOICE_NOT_MATCHABLE"
    INVOICE_NOT_MATCHED = "INVOICE_NOT_MATCHED"
    IDEMPOTENCY_KEY_CONFLICT = "IDEMPOTENCY_KEY_CONFLICT"
    INTERNAL = "INTERNAL"


class DomainError(Exception):
    """
    Base class for all expected business rejections.

    Subclasses set the class-level `code`, `http_status`, and `retriable`. The instance
    carries the human `message`, optional `hint`, and structured `details`.
    """

    code: ErrorCode = ErrorCode.INTERNAL
    http_status: int = 500
    retriable: bool = False

    def __init__(
        self,
        message: str,
        *,
        hint: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
        retriable: Optional[bool] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.details: dict[str, Any] = details or {}
        # Allow a per-instance override of the class default when it matters.
        if retriable is not None:
            self.retriable = retriable

    def to_dict(self) -> dict[str, Any]:
        """Shape the error exactly as it appears in the response envelope's `error` field."""
        return {
            "code": self.code.value,
            "message": self.message,
            "hint": self.hint,
            "details": self.details,
            "retriable": self.retriable,
        }


# --- Validation / routing ---------------------------------------------------------------

class ValidationError(DomainError):
    code = ErrorCode.VALIDATION_ERROR
    http_status = 422

    def __init__(
        self,
        message: str = "Request failed validation.",
        *,
        details: Optional[dict[str, Any]] = None,
        hint: Optional[str] = "Fix the listed fields and retry.",
    ) -> None:
        super().__init__(message, hint=hint, details=details)


# --- Vendor -----------------------------------------------------------------------------

class VendorNotFound(DomainError):
    code = ErrorCode.VENDOR_NOT_FOUND
    http_status = 404

    def __init__(self, vendor_id: str) -> None:
        super().__init__(
            f"Vendor '{vendor_id}' was not found.",
            hint="Check the vendor_id; list vendors to see valid ids.",
            details={"vendor_id": vendor_id},
        )


class VendorInactive(DomainError):
    code = ErrorCode.VENDOR_INACTIVE
    http_status = 409

    def __init__(self, vendor_id: str) -> None:
        super().__init__(
            f"Vendor '{vendor_id}' is inactive; a purchase order cannot be created against it.",
            hint="Use an active vendor.",
            details={"vendor_id": vendor_id},
        )


# --- Purchase order ---------------------------------------------------------------------

class PONotFound(DomainError):
    code = ErrorCode.PO_NOT_FOUND
    http_status = 404

    def __init__(self, po_id: str) -> None:
        super().__init__(
            f"Purchase order '{po_id}' was not found.",
            hint="Check the po_id.",
            details={"po_id": po_id},
        )


class InvoiceNotFound(DomainError):
    code = ErrorCode.INVOICE_NOT_FOUND
    http_status = 404

    def __init__(self, invoice_id: str) -> None:
        super().__init__(
            f"Invoice '{invoice_id}' was not found.",
            hint="Check the invoice_id.",
            details={"invoice_id": invoice_id},
        )


class InvalidState(DomainError):
    code = ErrorCode.INVALID_STATE
    http_status = 409

    def __init__(
        self,
        *,
        entity: str,
        entity_id: str,
        current: str,
        action: str,
        allowed_from: Iterable[str],
    ) -> None:
        allowed = list(allowed_from)
        allowed_text = ", ".join(allowed) if allowed else "—"
        super().__init__(
            f"Cannot {action} {entity} '{entity_id}' from status {current}.",
            hint=f"{action} is allowed only from: {allowed_text}.",
            details={
                "entity": entity,
                "id": entity_id,
                "current_status": current,
                "action": action,
                "allowed_from": allowed,
            },
        )


class ReceiveExceedsOrdered(DomainError):
    code = ErrorCode.RECEIVE_EXCEEDS_ORDERED
    http_status = 409

    def __init__(
        self,
        *,
        line_id: str,
        sku: str,
        qty_ordered: int,
        qty_received: int,
        attempted: int,
    ) -> None:
        outstanding = qty_ordered - qty_received
        super().__init__(
            f"Receiving {attempted} of '{sku}' would exceed the ordered quantity.",
            hint=f"At most {outstanding} more unit(s) can be received for this line.",
            details={
                "line_id": line_id,
                "sku": sku,
                "qty_ordered": qty_ordered,
                "qty_received": qty_received,
                "attempted": attempted,
                "outstanding": outstanding,
            },
        )


class LineNotInPO(DomainError):
    code = ErrorCode.LINE_NOT_IN_PO
    http_status = 422

    def __init__(self, *, line_id: str, po_id: str) -> None:
        super().__init__(
            f"Line '{line_id}' does not belong to purchase order '{po_id}'.",
            hint="Use line ids returned by GET /purchase-orders/{id}.",
            details={"line_id": line_id, "po_id": po_id},
        )


# --- Invoice / match --------------------------------------------------------------------

class DuplicateInvoiceNumber(DomainError):
    code = ErrorCode.DUPLICATE_INVOICE_NUMBER
    http_status = 409

    def __init__(self, *, vendor_id: str, invoice_number: str) -> None:
        super().__init__(
            f"Invoice number '{invoice_number}' already exists for vendor '{vendor_id}'.",
            hint="Use a unique invoice_number per vendor; this prevents double-billing.",
            details={"vendor_id": vendor_id, "invoice_number": invoice_number},
        )


class VendorMismatch(DomainError):
    code = ErrorCode.VENDOR_MISMATCH
    http_status = 409

    def __init__(self, *, invoice_vendor_id: str, po_vendor_id: str, po_id: str) -> None:
        super().__init__(
            "Invoice vendor does not match the purchase order's vendor.",
            hint="Create the invoice against the same vendor that owns the PO.",
            details={
                "invoice_vendor_id": invoice_vendor_id,
                "po_vendor_id": po_vendor_id,
                "po_id": po_id,
            },
        )


class PartialReceiptPending(DomainError):
    code = ErrorCode.PARTIAL_RECEIPT_PENDING
    http_status = 409
    # Retriable: once the outstanding goods are received, the same match will succeed.
    retriable = True

    def __init__(self, *, po_id: str, outstanding: list[dict[str, Any]]) -> None:
        super().__init__(
            f"Purchase order '{po_id}' is not fully received; goods are still outstanding.",
            hint=(
                f"Receive the outstanding lines via POST /purchase-orders/{po_id}/receive, "
                "then retry the match."
            ),
            details={"po_id": po_id, "outstanding": outstanding},
        )


class MatchAmountExceedsReceived(DomainError):
    code = ErrorCode.MATCH_AMOUNT_EXCEEDS_RECEIVED
    http_status = 409

    def __init__(self, *, invoice_id: str, invoice_amount: Decimal, received_value: Decimal) -> None:
        variance = invoice_amount - received_value
        super().__init__(
            f"Invoice amount {format_money(invoice_amount)} exceeds received goods value "
            f"{format_money(received_value)}.",
            hint="The invoice cannot exceed received value; reduce the amount or receive more goods.",
            details={
                "invoice_id": invoice_id,
                "invoice_amount": format_money(invoice_amount),
                "received_value": format_money(received_value),
                "variance": format_money(variance),
            },
        )


class InvoiceNotMatchable(DomainError):
    code = ErrorCode.INVOICE_NOT_MATCHABLE
    http_status = 409

    def __init__(self, *, invoice_id: str, current: str) -> None:
        super().__init__(
            f"Invoice '{invoice_id}' cannot be matched from status {current}.",
            hint="Only PENDING invoices can be matched.",
            details={"invoice_id": invoice_id, "current_status": current},
        )


class InvoiceNotMatched(DomainError):
    code = ErrorCode.INVOICE_NOT_MATCHED
    http_status = 409

    def __init__(self, *, invoice_id: str, current: str) -> None:
        super().__init__(
            f"Invoice '{invoice_id}' is not matched (status {current}); it cannot be approved.",
            hint="Run POST /invoices/{id}/match successfully before approving.",
            details={"invoice_id": invoice_id, "current_status": current},
        )


# --- Cross-cutting ----------------------------------------------------------------------

class IdempotencyKeyConflict(DomainError):
    code = ErrorCode.IDEMPOTENCY_KEY_CONFLICT
    http_status = 409

    def __init__(self, key: str) -> None:
        super().__init__(
            f"Idempotency-Key '{key}' was already used with a different request body.",
            hint="Use a fresh Idempotency-Key for a different operation.",
            details={"idempotency_key": key},
        )


class InternalError(DomainError):
    code = ErrorCode.INTERNAL
    http_status = 500

    def __init__(self, message: str = "An internal error occurred.") -> None:
        super().__init__(
            message,
            hint="Retry later; if it persists, contact support.",
        )
