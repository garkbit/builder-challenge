"""
Structured (JSON) logging plus per-request correlation ids.

Every request gets a `request_id`; the caller may also pass an `x-trace-id` header to tie
together a whole workflow (e.g. an agent driving create -> submit -> receive -> match ->
approve). Both ids live in context variables so any log line emitted while handling a
request automatically carries them — that is what makes an agent's full P2P run
reconstructable from the logs.
"""
from __future__ import annotations

import contextvars
import json
import logging
import sys
from typing import Any, Optional

# Context variables are per-async-task storage. The middleware sets them at the start of
# each request; anything logged downstream picks them up without having to pass them around.
request_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "request_id", default=None
)
trace_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "trace_id", default=None
)


class JsonFormatter(logging.Formatter):
    """Render each log record as a single JSON line, including the correlation ids."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(),
            "trace_id": trace_id_var.get(),
        }
        # `log_event` stashes structured fields here so we can log domain ids etc.
        extra = getattr(record, "extra_fields", None)
        if extra:
            payload.update(extra)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    """Install the JSON formatter on the root logger. Safe to call more than once."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)


def get_logger(name: str = "p2p") -> logging.Logger:
    return logging.getLogger(name)


def log_event(logger: logging.Logger, message: str, **fields: Any) -> None:
    """Emit an info-level event with structured key/value fields attached."""
    logger.info(message, extra={"extra_fields": fields})
