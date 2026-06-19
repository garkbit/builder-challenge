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
    # --- Resource codes (filled out in later steps) ---
    "PO_NOT_FOUND": ErrorSpec(404, "Purchase order not found.", "Check the purchase-order id."),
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
