"""Transport-layer orchestration of idempotent mutations (REQUIREMENTS.md C3).

``run_idempotent`` wraps a mutation so that:
- a missing key on a *required* endpoint -> ``IDEMPOTENCY_KEY_REQUIRED`` (400);
- a repeat with the same key + same body -> the original result is **replayed** (before any
  state validation), flagged ``meta.idempotent_replay``;
- a repeat with the same key + a different body -> ``IDEMPOTENCY_KEY_REUSED`` (409);
- otherwise the mutation runs and its result is recorded for future replays.

The ``produce`` callable performs the actual mutation and returns ``(status_code, data)``.
"""
from __future__ import annotations

from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import JSONResponse

from app.api.envelope import ok
from app.domain.errors import AppError
from app.domain.idempotency import canonical_body_hash, identity_for


# Upper bound on an Idempotency-Key length (it is used as an in-memory dict identity).
_MAX_KEY_LEN = 200


def _resolve_key(request: Request) -> str | None:
    """Return a usable Idempotency-Key, or None if absent/blank. A whitespace-only key is
    treated as *missing* — otherwise an agent could satisfy the "required key" guard with
    spaces, defeating the whole point (the un-keyed retry would still be possible)."""
    raw = request.headers.get("idempotency-key")
    if raw is None:
        return None
    key = raw.strip()
    if not key:
        return None  # blank / whitespace-only -> treat as missing
    if len(key) > _MAX_KEY_LEN:
        raise AppError(
            "VALIDATION_ERROR",
            details={"reason": f"Idempotency-Key too long (max {_MAX_KEY_LEN} chars)"},
        )
    return key


def run_idempotent(
    request: Request,
    body_data: dict,
    produce: Callable[[], tuple[int, dict]],
    *,
    required: bool,
) -> JSONResponse:
    store = request.app.state.idempotency_store
    key = _resolve_key(request)

    if not key:
        if required:
            raise AppError("IDEMPOTENCY_KEY_REQUIRED")
        # No key and not required: run normally, no dedup.
        status, data = produce()
        return ok(request, data, status_code=status)

    identity = identity_for(request.method, request.url.path, key)
    body_hash = canonical_body_hash(body_data)
    existing = store.get(identity)

    if existing is not None:
        if existing["body_hash"] != body_hash:
            raise AppError("IDEMPOTENCY_KEY_REUSED", details={"key": key})
        # Replay the original result BEFORE running (and thus before any state-transition
        # validation). Use the current trace_id so the retry is traceable; flag the replay.
        return ok(
            request,
            existing["data"],
            status_code=existing["status"],
            meta={"idempotent_replay": True},
        )

    status, data = produce()
    # Record only on success (produce raises on failure, which we never store — a failed
    # mutation changed nothing, so a later retry can safely re-attempt).
    store.put(identity, {"body_hash": body_hash, "status": status, "data": data})
    return ok(request, data, status_code=status)
