"""Request-body parsing with exact decimals (transport helper).

The standard JSON parser turns a wire number like ``10.00`` into a binary ``float`` *before*
any validation runs, which would corrupt money. We instead read the raw body and parse with
``parse_float=Decimal`` so money arrives exact, then validate against a Pydantic model.

Both failure modes (malformed JSON, schema mismatch) become a single ``VALIDATION_ERROR``
(400) envelope with field-level details, so an agent gets a consistent, actionable error.
"""
from __future__ import annotations

import json
from decimal import Decimal
from typing import TypeVar

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ValidationError
from starlette.requests import Request

from app.domain.errors import AppError

ModelT = TypeVar("ModelT", bound=BaseModel)


async def parse_body(request: Request, model: type[ModelT]) -> ModelT:
    raw = await request.body()
    try:
        # parse_float=Decimal => "10.00" stays Decimal('10.00'), not float 10.0. Integers and
        # strings are untouched (ints stay int, strings stay str).
        data = json.loads(raw, parse_float=Decimal) if raw else {}
    except json.JSONDecodeError as exc:
        raise AppError("VALIDATION_ERROR", details={"reason": "malformed JSON", "error": str(exc)})
    if not isinstance(data, dict):
        raise AppError("VALIDATION_ERROR", details={"reason": "request body must be a JSON object"})
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise AppError("VALIDATION_ERROR", details={"errors": jsonable_encoder(exc.errors())})
