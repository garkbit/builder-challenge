"""The single response shape every endpoint uses (REQUIREMENTS.md C1).

- Success: ``{"data": <resource-or-collection>, "meta": {...}, "error": null}``
- Failure: ``{"data": null, "meta": {...}, "error": {"code","message","hint","details"}}``

Using one predictable envelope everywhere means an AI agent never has to guess the shape of
a response. We build and return ``JSONResponse`` objects explicitly (rather than returning
plain dicts and letting FastAPI serialize them) so that *we* control serialization — most
importantly, money must be pre-rendered to 2-dp strings and must never reach the JSON
encoder as a raw ``Decimal`` or ``float`` (see REQUIREMENTS.md C2).
"""
from __future__ import annotations

from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from app.domain.errors import ERROR_REGISTRY


def _meta(request: Request, extra: dict | None) -> dict:
    """Assemble the ``meta`` block. ``trace_id`` is always present (set on ``request.state``
    by the trace middleware in ``app/observability.py``) so a whole agent workflow can be
    traced end to end. ``extra`` carries optional per-response flags (e.g. ``noop``)."""
    meta: dict[str, Any] = {"trace_id": getattr(request.state, "trace_id", None)}
    if extra:
        meta.update(extra)
    return meta


def ok(request: Request, data: Any, *, status_code: int = 200, meta: dict | None = None) -> JSONResponse:
    """Build a success envelope.

    ``data`` must already contain only JSON-native types — in particular money must already
    be a 2-dp string, never a ``Decimal``/``float`` (enforced by the serialization helpers
    added in later steps).
    """
    return JSONResponse(
        {"data": data, "meta": _meta(request, meta), "error": None},
        status_code=status_code,
    )


def error_response(
    request: Request,
    *,
    code: str,
    message: str,
    hint: str,
    details: dict | None,
    status_code: int,
) -> JSONResponse:
    """Build a failure envelope from an error's code/message/hint/details."""
    return JSONResponse(
        {
            "data": None,
            "meta": _meta(request, None),
            "error": {"code": code, "message": message, "hint": hint, "details": details},
        },
        status_code=status_code,
    )


def error_from_code(
    request: Request, code: str, *, details: dict | None = None, status_code: int | None = None
) -> JSONResponse:
    """Build a failure envelope by looking the code up in the registry (Appendix A).

    This is the shared path used by the ``AppError`` handler and the framework error handlers
    (404/405/422/500) so that *every* error response — ours or the framework's — comes out in
    the one envelope shape. ``status_code`` may override the registry status when the
    framework's own status should be preserved (e.g. an unusual HTTP status)."""
    spec = ERROR_REGISTRY[code]
    return error_response(
        request,
        code=code,
        message=spec.message,
        hint=spec.hint,
        details=details,
        status_code=status_code if status_code is not None else spec.status,
    )
