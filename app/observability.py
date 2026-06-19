"""Request tracing and structured logging (REQUIREMENTS.md C14).

Every request gets a ``trace_id``. We accept an inbound ``X-Trace-Id`` header *only if it
looks safe*; otherwise we generate a fresh one. The validated/generated id is echoed back in
the response (both the body ``meta`` and the ``X-Trace-Id`` header) and written to one
structured log line.

Why the validation matters (security): an attacker could put newline characters in the
inbound header to forge extra log lines ("log injection") or split the HTTP response
("header injection"). So we **never** log or echo a raw inbound value — only one that has
passed the allow-list check below.
"""
from __future__ import annotations

import logging
import re
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.api.envelope import error_from_code

logger = logging.getLogger("p2p")

# Configure our logger once, at import time, so the per-request line is actually emitted
# regardless of how uvicorn/pytest set up the root logger. We attach our own handler and
# stop propagation so the line isn't duplicated by a parent logger.
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

# Allowed shape for an inbound trace id: letters, digits, dot, underscore, hyphen; 1..128
# chars; no spaces, no newlines, no control characters. Anything else is rejected.
# NOTE: no ^/$ anchors — we use re.fullmatch below. In Python, `$` also matches *before* a
# single trailing newline, so `re.match(r"...$", "legit\n")` would WRONGLY accept "legit\n"
# and let a newline through (log/header injection). fullmatch requires the whole string to
# match, closing that hole.
_TRACE_RE = re.compile(r"[A-Za-z0-9._-]{1,128}")


def _resolve_trace_id(raw: str | None) -> str:
    """Return a safe trace id: the inbound value if it passes the allow-list, else a fresh
    generated one. This is the single chokepoint that guarantees no untrusted string is ever
    used as a trace id."""
    if raw is not None and _TRACE_RE.fullmatch(raw):
        return raw
    return "trace-" + uuid.uuid4().hex


class TraceMiddleware(BaseHTTPMiddleware):
    """Stamps a ``trace_id`` on every request and logs one structured line per request.

    We use ``request.state`` (not a context variable) to carry the id, because Starlette's
    base middleware runs the downstream handler in a separate task where context variables
    don't reliably propagate; ``request.state`` is backed by the shared ASGI scope, so it is
    visible to the handler and the exception handler alike.
    """

    async def dispatch(self, request: Request, call_next):
        trace_id = _resolve_trace_id(request.headers.get("x-trace-id"))
        request.state.trace_id = trace_id
        # The AppError handler sets this if the request fails, so we can log the code below.
        request.state.error_code = None

        try:
            response = await call_next(request)
        except Exception:
            # A genuine bug (any non-AppError exception) escaped the handlers. We catch it
            # HERE — rather than letting Starlette's outer error middleware return a bare
            # text/plain 500 — so that even a crash still produces the C1 envelope, the
            # X-Trace-Id header, and a log line. We log the full traceback but never leak it
            # to the caller (the envelope carries only a generic code + the trace_id).
            logger.exception(
                "trace_id=%s method=%s path=%s unhandled exception",
                trace_id, request.method, request.url.path,
            )
            request.state.error_code = "INTERNAL_ERROR"
            response = error_from_code(request, "INTERNAL_ERROR")

        response.headers["X-Trace-Id"] = trace_id
        logger.info(
            "trace_id=%s method=%s path=%s status=%s code=%s",
            trace_id,
            request.method,
            request.url.path,
            response.status_code,
            getattr(request.state, "error_code", None),
        )
        return response
