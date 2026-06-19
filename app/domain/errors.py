"""Application error model.

Every failure in the API is expressed as an ``AppError`` that carries a *stable machine
code* (see REQUIREMENTS.md Appendix A). The transport layer turns an ``AppError`` into the
standard error envelope (see ``app/api/envelope.py``). Business code only ever *raises*
``AppError`` — it never builds an HTTP response itself. That keeps the business logic
separate from the transport layer (a core convention in CLAUDE.md).

For a reader new to this codebase: the "code" (e.g. ``VENDOR_INACTIVE``) is the contract an
AI agent keys on to decide what to do next. The HTTP status is only a coarse hint.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ErrorSpec:
    """The fixed facts about one error code.

    - ``status``: the HTTP status code to return.
    - ``message``: a short, human-readable explanation.
    - ``hint``: the recommended *next action* for the caller. This is what lets an AI agent
      recover on its own (e.g. "Receive the remaining quantity before matching.").
    """

    status: int
    message: str
    hint: str


# The error-code registry: the single source of truth in code, mirroring REQUIREMENTS.md
# Appendix A. Later build steps add their codes here as the endpoints that emit them are
# built. Step 1 only needs PO_NOT_FOUND (to prove the error envelope end-to-end).
ERROR_REGISTRY: dict[str, ErrorSpec] = {
    # --- Transport / framework-level codes (REQUIREMENTS.md Appendix A, "transport" rows) ---
    # These keep the envelope consistent even for responses the framework would otherwise
    # generate itself (unknown route, wrong method, malformed body, unexpected crash).
    "VALIDATION_ERROR": ErrorSpec(
        400, "Request body failed validation.", "Fix the fields listed in details and retry."
    ),
    "NOT_FOUND": ErrorSpec(404, "No route matches this path.", "Check the URL and method."),
    "METHOD_NOT_ALLOWED": ErrorSpec(
        405, "HTTP method not allowed for this path.", "Use a documented method for this endpoint."
    ),
    "INTERNAL_ERROR": ErrorSpec(
        500, "Unexpected server error.", "Retry; if it persists, report the trace_id."
    ),
    # --- Vendor ---
    "VENDOR_NOT_FOUND": ErrorSpec(404, "Vendor not found.", "Check the vendor id."),
    "VENDOR_INACTIVE": ErrorSpec(
        422, "Vendor is inactive.", "Use an active vendor; inactive vendors cannot take new POs."
    ),
    # --- Purchase order ---
    "PO_NOT_FOUND": ErrorSpec(404, "Purchase order not found.", "Check the purchase-order id."),
    "PO_NO_LINE_ITEMS": ErrorSpec(
        422, "A purchase order needs at least one line item.", "Add one or more line items."
    ),
    "INVALID_QUANTITY": ErrorSpec(
        422, "Quantity must be a positive integer.", "Send a whole number greater than zero."
    ),
    "INVALID_UNIT_COST": ErrorSpec(
        422, "Unit cost must be positive with at most 2 decimal places.",
        "Send a positive amount like 12.50.",
    ),
    "INVALID_STATE_TRANSITION": ErrorSpec(
        409, "Operation not allowed from the current status.",
        "See details.current_status and details.allowed for the valid next steps.",
    ),
    # --- Goods receipt ---
    "IDEMPOTENCY_KEY_REQUIRED": ErrorSpec(
        400, "This mutation requires an Idempotency-Key header.",
        "Resend with a unique, stable Idempotency-Key so retries don't double-apply.",
    ),
    "IDEMPOTENCY_KEY_REUSED": ErrorSpec(
        409, "Idempotency-Key already used with a different request body.",
        "Use a fresh Idempotency-Key for a different request.",
    ),
    "LINE_NOT_ON_PO": ErrorSpec(
        422, "The referenced line/SKU is not on this purchase order.",
        "Use a po_line_id (or SKU) that exists on the PO.",
    ),
    "AMBIGUOUS_SKU_LINE": ErrorSpec(
        422, "This SKU appears on more than one line; the receipt is ambiguous.",
        "Resend keyed by po_line_id (see details.candidates).",
    ),
    "QTY_EXCEEDS_ORDERED": ErrorSpec(
        422, "Cumulative received quantity would exceed the ordered quantity.",
        "Receive at most the outstanding quantity (see details).",
    ),
    # --- Invoice ---
    "INVOICE_NOT_FOUND": ErrorSpec(404, "Invoice not found.", "Check the invoice id."),
    "PO_NOT_INVOICEABLE": ErrorSpec(
        422, "The purchase order is not in an invoiceable state.",
        "Submit (and receive) the PO before invoicing it.",
    ),
    "VENDOR_PO_MISMATCH": ErrorSpec(
        422, "Invoice vendor does not match the purchase order's vendor.",
        "Use the same vendor as the PO.",
    ),
    "DUPLICATE_INVOICE": ErrorSpec(
        409, "An invoice with this number already exists for this vendor.",
        "Use a unique invoice_number per vendor (duplicate-payment guard).",
    ),
    "PO_ALREADY_INVOICED": ErrorSpec(
        409, "This purchase order already has an invoice.",
        "One invoice per PO is allowed in this build.",
    ),
    "INVALID_AMOUNT": ErrorSpec(
        422, "Invoice amount must be positive with at most 2 decimal places.",
        "Send a positive amount like 1250.00.",
    ),
    # --- 3-way match ---
    "RECEIPT_INCOMPLETE": ErrorSpec(
        422, "Goods are not fully received; matching is blocked.",
        "Receive the remaining quantity (see details.shortfalls) before matching.",
    ),
    "AMOUNT_EXCEEDS_RECEIVED": ErrorSpec(
        422, "Invoice amount is greater than the received goods value.",
        "Correct the invoice amount to equal the received value (overpayment guard).",
    ),
    "AMOUNT_BELOW_RECEIVED": ErrorSpec(
        422, "Invoice amount is less than the received goods value.",
        "Correct the invoice amount to equal the received value (exact-match rule).",
    ),
    # --- GL posting / approve ---
    "INVOICE_NOT_MATCHED": ErrorSpec(
        422, "Only a MATCHED invoice can be approved.",
        "Run the 3-way match successfully before approving.",
    ),
    "NO_EXPENSE_ACCOUNT_FOR_CATEGORY": ErrorSpec(
        422, "No expense account is mapped for the vendor's category.",
        "Map an expense account for the vendor category (defensive; seed data prevents this).",
    ),
    # --- Stretch (S3); registered so they're documented even before S3 is built ---
    "AGENT_RESOLUTION_FAILED": ErrorSpec(
        422, "Could not resolve the vendor or SKU named in the instruction.",
        "Disambiguate using details.candidates; do not guess.",
    ),
    "AGENT_UNSUPPORTED_INTENT": ErrorSpec(
        422, "The instruction is not a supported action.",
        "Use a supported operation (e.g. create a purchase order).",
    ),
    # NOTE: CREDIT_LIMIT_EXCEEDED (S2) is an event/log signal, not an HTTP error, so it has no
    # ErrorSpec here — it is emitted by the background credit check, not raised as an AppError.
}


class AppError(Exception):
    """Raised in the service layer to reject an operation with a known, documented code.

    ``details`` carries structured specifics (offending fields, ids, expected-vs-actual
    amounts) that flow into the error envelope so an agent can act without parsing prose.
    """

    def __init__(self, code: str, *, details: dict | None = None) -> None:
        # Guard: refuse to raise a code we never registered. Without this, a typo could ship
        # an error whose code is absent from the agent contract (Appendix A). Failing here,
        # loudly and early, makes "every emitted code is documented" an enforced invariant.
        if code not in ERROR_REGISTRY:
            raise KeyError(f"Unregistered error code: {code!r}")
        self.code = code
        self.details = details
        self.spec = ERROR_REGISTRY[code]
        super().__init__(f"{code}: {self.spec.message}")
