"""Request-body parsing with exact decimals (transport helper).

The standard JSON parser turns a wire number like ``10.00`` into a binary ``float`` *before*
any validation runs, which would corrupt money. We instead read the raw body and parse with
``parse_float=Decimal`` so money arrives exact, then validate against a Pydantic model.

Both failure modes (malformed JSON, schema mismatch) become a single ``VALIDATION_ERROR``
(400) envelope with field-level details, so an agent gets a consistent, actionable error.

Reading and validating are separate functions because idempotent endpoints need the raw dict
(to fingerprint the body) before deciding whether to validate-and-run or replay.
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


async def read_json_dict(request: Request) -> dict:
    """Read and parse the request body into a dict, keeping numbers exact (Decimal). Raises
    ``VALIDATION_ERROR`` for malformed JSON or a non-object body."""
    raw = await request.body()
    try:
        data = json.loads(raw, parse_float=Decimal) if raw else {}
    except json.JSONDecodeError as exc:
        raise AppError("VALIDATION_ERROR", details={"reason": "malformed JSON", "error": str(exc)})
    if not isinstance(data, dict):
        raise AppError("VALIDATION_ERROR", details={"reason": "request body must be a JSON object"})
    return data


def validate_model(model: type[ModelT], data: dict) -> ModelT:
    """Validate an already-parsed dict against a Pydantic model, mapping schema errors to a
    ``VALIDATION_ERROR`` envelope."""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise AppError("VALIDATION_ERROR", details={"errors": jsonable_encoder(exc.errors())})


async def parse_body(request: Request, model: type[ModelT]) -> ModelT:
    """Convenience: read + validate in one call (for endpoints that don't need the raw dict)."""
    return validate_model(model, await read_json_dict(request))
