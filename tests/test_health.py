"""Step 1 (C5, C14): health endpoint and trace-id behavior."""
from __future__ import annotations

from app.observability import _resolve_trace_id


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["data"] == {"status": "ok"}
    assert body["error"] is None
    assert body["meta"]["trace_id"]  # always present


def test_trace_echoed_when_valid(client):
    r = client.get("/health", headers={"X-Trace-Id": "t-abc"})
    assert r.headers["x-trace-id"] == "t-abc"
    assert r.json()["meta"]["trace_id"] == "t-abc"


def test_trace_generated_when_absent(client):
    r = client.get("/health")
    tid = r.json()["meta"]["trace_id"]
    assert tid.startswith("trace-")
    assert r.headers["x-trace-id"] == tid


def test_trace_regenerated_when_hostile_over_http(client):
    # A header-safe but allow-list-invalid value (contains a space, and is too long) must be
    # dropped and replaced. (Raw CR/LF can't travel through the HTTP client, so the pure
    # injection vector is covered by the unit test below.)
    hostile = "x " * 100  # spaces -> fails the allow-list; also > 128 chars
    r = client.get("/health", headers={"X-Trace-Id": hostile})
    tid = r.json()["meta"]["trace_id"]
    assert tid.startswith("trace-")
    assert r.headers["x-trace-id"] == tid
    assert " " not in r.headers["x-trace-id"]


def test_resolve_trace_id_rejects_injection_and_oversize():
    # The actual security check, exercised directly with raw strings the HTTP layer forbids.
    assert _resolve_trace_id("bad\r\ninject").startswith("trace-")
    assert _resolve_trace_id("with control\x00char").startswith("trace-")
    assert _resolve_trace_id("x" * 129).startswith("trace-")
    assert _resolve_trace_id("café-non-ascii").startswith("trace-")
    # Valid values pass through unchanged.
    assert _resolve_trace_id("t-abc.123_OK") == "t-abc.123_OK"
    assert _resolve_trace_id(None).startswith("trace-")


def test_resolve_trace_id_rejects_trailing_newline():
    # Regression for the `$`-vs-fullmatch bug: a TRAILING newline must NOT slip through
    # (Python's `$` matches before a final \n; fullmatch closes that hole).
    assert _resolve_trace_id("legit\n").startswith("trace-")
    assert _resolve_trace_id("legit\r").startswith("trace-")
    assert _resolve_trace_id("legit\n\n").startswith("trace-")
