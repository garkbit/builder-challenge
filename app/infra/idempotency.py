"""
Idempotency support for POST mutations.

An agent may retry a request it never saw the response to (timeout, crash). To make retries
safe, a caller passes an `Idempotency-Key` header. The first time we see a key we run the
operation and remember its response; a replay with the same key returns that stored response
with no second side effect. Reusing a key with a *different* body is a caller bug and is
rejected (`IDEMPOTENCY_KEY_CONFLICT`).

This in-memory store is per-app-process, which is all the challenge needs. A production
build would back it with the database; the interface here would not change.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Optional

from app.domain.errors import IdempotencyKeyConflict


def _hash_body(body: Any) -> str:
    """Stable fingerprint of a request body so we can detect 'same key, different body'."""
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass
class _Record:
    body_hash: str
    response: Any


class IdempotencyStore:
    def __init__(self) -> None:
        self._records: dict[str, _Record] = {}

    def lookup(self, key: Optional[str], body: Any) -> Optional[Any]:
        """
        Return the stored response if this key was already used with the same body (a replay),
        None if the key is new (caller should proceed), and raise IdempotencyKeyConflict if the
        key was used with a different body.
        """
        if not key:
            return None
        record = self._records.get(key)
        if record is None:
            return None
        if record.body_hash != _hash_body(body):
            raise IdempotencyKeyConflict(key)
        return record.response

    def save(self, key: Optional[str], body: Any, response: Any) -> None:
        """Remember the response for this key so a later replay can return it verbatim."""
        if not key:
            return
        self._records[key] = _Record(body_hash=_hash_body(body), response=response)
