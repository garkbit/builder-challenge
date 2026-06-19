"""Idempotency store and request-body fingerprinting (REQUIREMENTS.md C3).

An idempotency record is keyed by ``(method, resolved route incl. path id, key)`` — so the
same ``Idempotency-Key`` used against two different POs is two independent identities, and the
same key on two different endpoints never collides.

Body equality is compared on a *canonical fingerprint* of the request: keys are sorted and
numbers are normalized (``12.5`` == ``12.50``, ``100`` == ``100.0``), so a retry that
re-serializes the same logical request still matches and replays, rather than being mistaken
for a different request.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal


class IdempotencyStore:
    """In-memory store of idempotency records, one per app instance (process lifetime).

    Each record is ``{"body_hash", "status", "data"}`` — enough to replay the original result.
    Concurrency of in-flight duplicates is out of scope (single-process dev server).
    """

    def __init__(self) -> None:
        self._records: dict[tuple, dict] = {}

    def get(self, identity: tuple) -> dict | None:
        return self._records.get(identity)

    def put(self, identity: tuple, record: dict) -> None:
        self._records[identity] = record


def identity_for(method: str, path: str, key: str) -> tuple:
    """Build the idempotency identity. ``path`` is the resolved request path (it already
    includes any concrete id, e.g. ``/purchase-orders/po-123/receive``)."""
    return (method, path, key)


def _normalize(value):
    """Recursively normalize a parsed JSON value into a canonical, comparison-stable form."""
    if isinstance(value, bool):  # bool before int (bool is an int subclass)
        return value
    if isinstance(value, int):
        return "num:" + str(Decimal(value).normalize())
    if isinstance(value, Decimal):
        return "num:" + str(value.normalize())
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    return value


def canonical_body_hash(data) -> str:
    """A stable SHA-256 fingerprint of the request body, independent of JSON key order and
    numeric formatting. (The data is the dict produced by ``read_json_dict`` with
    ``parse_float=Decimal``, so all numbers are int/Decimal — never float.)"""
    encoded = json.dumps(_normalize(data), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
