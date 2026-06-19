"""State-transition rules for the PO and Invoice lifecycles (REQUIREMENTS.md C13 #7).

A state machine is just a map of "from this status, which statuses may I move to next?".
Centralizing it here (rather than scattering ``if status == ...`` checks across services)
means every illegal transition is rejected the same way, with the same machine code.
"""
from __future__ import annotations

from app.domain.enums import InvoiceStatus, POStatus
from app.domain.errors import AppError

# Allowed forward transitions. A status mapping to an empty set is terminal.
PO_TRANSITIONS: dict[POStatus, set[POStatus]] = {
    POStatus.DRAFT: {POStatus.SUBMITTED},
    POStatus.SUBMITTED: {POStatus.RECEIVED},
    POStatus.RECEIVED: {POStatus.CLOSED},
    POStatus.CLOSED: set(),
}

INVOICE_TRANSITIONS: dict[InvoiceStatus, set[InvoiceStatus]] = {
    InvoiceStatus.PENDING: {InvoiceStatus.MATCHED},
    InvoiceStatus.MATCHED: {InvoiceStatus.APPROVED},
    InvoiceStatus.APPROVED: {InvoiceStatus.PAID},
    InvoiceStatus.PAID: set(),
}


def can_transition(table: dict, current, target) -> bool:
    """Pure predicate: is ``current -> target`` an allowed move in ``table``?"""
    return target in table.get(current, set())


def assert_transition(table: dict, current, target) -> None:
    """Raise ``INVALID_STATE_TRANSITION`` if ``current -> target`` is not allowed.

    The ``details`` give an agent everything it needs to recover: where the resource is now,
    what was attempted, and which transitions are legal from here.

    Note: the approve endpoint does NOT use this for its "must be MATCHED" check — that case
    has its own, more specific code ``INVOICE_NOT_MATCHED`` (see REQUIREMENTS.md C13 #3/#7).
    """
    if not can_transition(table, current, target):
        raise AppError(
            "INVALID_STATE_TRANSITION",
            details={
                "current_status": getattr(current, "value", current),
                "attempted": getattr(target, "value", target),
                "allowed": sorted(getattr(s, "value", s) for s in table.get(current, set())),
            },
        )
