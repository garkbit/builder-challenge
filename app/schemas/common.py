"""
The response envelope — the contract every endpoint speaks.

Success and failure share the same top-level shape so an agent can parse responses without
special cases:

    { "ok": bool, "data": <payload|null>, "error": <ErrorBody|null>, "meta": {...} }

The Pydantic models document the contract (and tests assert against them). On the wire we
render through `AppJSONResponse`, which guarantees money is emitted as a fixed 2dp string
(never a float), enums as their value, and datetimes as ISO-8601.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Optional

from fastapi.responses import JSONResponse
from pydantic import BaseModel, BeforeValidator, Field

from app.domain.errors import DomainError
from app.domain.money import MoneyError, format_money, to_money
from app.infra.logging import request_id_var, trace_id_var


def _coerce_money(value: Any) -> Decimal:
    """
    Pydantic validator: turn an incoming money value into a safe 2dp Decimal at the boundary.
    Re-raises money problems as ValueError so they surface as a clean VALIDATION_ERROR.
    """
    try:
        return to_money(value)
    except MoneyError as exc:
        raise ValueError(str(exc))


# Reusable type for money request fields. Use as: `amount: MoneyField`.
MoneyField = Annotated[Decimal, BeforeValidator(_coerce_money)]


class Meta(BaseModel):
    request_id: Optional[str] = None
    trace_id: Optional[str] = None
    idempotent_replay: bool = False


class ErrorBody(BaseModel):
    code: str
    message: str
    hint: Optional[str] = None
    details: dict[str, Any] = Field(default_factory=dict)
    retriable: bool = False


class Envelope(BaseModel):
    ok: bool
    data: Optional[Any] = None
    error: Optional[ErrorBody] = None
    meta: Meta


def _json_default(obj: Any) -> Any:
    """Fallback serialiser: money -> 2dp string, enums -> value, datetimes -> ISO string."""
    if isinstance(obj, Decimal):
        return format_money(obj)
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serialisable")


class AppJSONResponse(JSONResponse):
    """JSON response that knows how to render Decimal/Enum/datetime safely."""

    def render(self, content: Any) -> bytes:
        # allow_nan=False keeps NaN/Infinity out of our JSON entirely.
        return json.dumps(content, default=_json_default, allow_nan=False).encode("utf-8")


def _meta(idempotent_replay: bool = False) -> dict[str, Any]:
    """Build the meta block from the current request's correlation ids."""
    return {
        "request_id": request_id_var.get(),
        "trace_id": trace_id_var.get(),
        "idempotent_replay": idempotent_replay,
    }


def success(
    data: Any,
    *,
    status_code: int = 200,
    idempotent_replay: bool = False,
) -> AppJSONResponse:
    """Wrap a payload in a success envelope."""
    body = {"ok": True, "data": data, "error": None, "meta": _meta(idempotent_replay)}
    return AppJSONResponse(content=body, status_code=status_code)


def failure(error: DomainError) -> AppJSONResponse:
    """Wrap a DomainError in a failure envelope using its own HTTP status."""
    body = {"ok": False, "data": None, "error": error.to_dict(), "meta": _meta()}
    return AppJSONResponse(content=body, status_code=error.http_status)


def failure_from(
    *,
    code: str,
    message: str,
    status_code: int,
    hint: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
    retriable: bool = False,
) -> AppJSONResponse:
    """Build a failure envelope directly (for non-DomainError cases like 404/405 routing)."""
    body = {
        "ok": False,
        "data": None,
        "error": {
            "code": code,
            "message": message,
            "hint": hint,
            "details": details or {},
            "retriable": retriable,
        },
        "meta": _meta(),
    }
    return AppJSONResponse(content=body, status_code=status_code)
