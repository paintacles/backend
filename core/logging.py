"""Structured logging: single JSON line per record on stdout.

No third-party logger — stdlib only. The request id is carried in a
contextvar set by RequestIDMiddleware; records outside a request log "-".
"""

import contextvars
import json
import logging
import re
import sys
from datetime import UTC, datetime

request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

_configured = False

# The Printful and Brevo webhook secrets are the last segment of their URLs, and servers log
# request lines.
_URL_SECRET = re.compile(r"(/webhooks/(?:printful|brevo)/)[^\s/?\"']+")


def redact(text: str) -> str:
    return _URL_SECRET.sub(r"\1[Filtered]", text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_ctx.get(),
            "msg": redact(record.getMessage()),
        }
        # Without this an unhandled error logs as a bare "Exception in ASGI application" and the
        # production logs cannot say what failed. The text carries no frame locals; the database
        # engine hides bound parameters (core/db.py), so a failed query does not echo its values.
        if record.exc_info and record.exc_info[0] is not None:
            entry["exc_type"] = record.exc_info[0].__name__
            entry["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry)


def configure(level: str = "INFO") -> None:
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    _configured = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
