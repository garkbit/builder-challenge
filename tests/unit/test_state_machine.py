"""Step 2 (C13 #7): the PO and Invoice state machines reject illegal transitions."""
from __future__ import annotations

import pytest

from app.domain.enums import InvoiceStatus, POStatus
from app.domain.errors import AppError
from app.domain.state_machine import (
    INVOICE_TRANSITIONS,
    PO_TRANSITIONS,
    assert_transition,
    can_transition,
)


def test_po_legal_transitions():
    assert can_transition(PO_TRANSITIONS, POStatus.DRAFT, POStatus.SUBMITTED)
    assert can_transition(PO_TRANSITIONS, POStatus.SUBMITTED, POStatus.RECEIVED)
    assert can_transition(PO_TRANSITIONS, POStatus.RECEIVED, POStatus.CLOSED)


def test_po_illegal_transitions_raise():
    # A couple of representative illegal moves.
    with pytest.raises(AppError) as ei:
        assert_transition(PO_TRANSITIONS, POStatus.DRAFT, POStatus.RECEIVED)  # skips SUBMITTED
    assert ei.value.code == "INVALID_STATE_TRANSITION"
    assert ei.value.details["current_status"] == "DRAFT"
    assert "SUBMITTED" in ei.value.details["allowed"]

    with pytest.raises(AppError):
        assert_transition(PO_TRANSITIONS, POStatus.CLOSED, POStatus.SUBMITTED)  # terminal


def test_invoice_legal_and_illegal():
    assert can_transition(INVOICE_TRANSITIONS, InvoiceStatus.PENDING, InvoiceStatus.MATCHED)
    assert can_transition(INVOICE_TRANSITIONS, InvoiceStatus.MATCHED, InvoiceStatus.APPROVED)
    with pytest.raises(AppError):
        assert_transition(INVOICE_TRANSITIONS, InvoiceStatus.PENDING, InvoiceStatus.APPROVED)
    with pytest.raises(AppError):
        assert_transition(INVOICE_TRANSITIONS, InvoiceStatus.APPROVED, InvoiceStatus.MATCHED)


def test_legal_transition_does_not_raise():
    # assert_transition returns None and does not raise for a legal move.
    assert assert_transition(PO_TRANSITIONS, POStatus.DRAFT, POStatus.SUBMITTED) is None
