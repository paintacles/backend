"""Request-id middleware (pure ASGI — no BaseHTTPMiddleware edge cases).

Accepts an inbound `X-Request-ID` or mints one; echoes it back and binds it
for the logging contextvar so every line in the request is correlatable.
"""

import re
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from core.errors import ErrorDetail, ErrorResponse
from core.logging import request_id_ctx

HEADER = b"x-request-id"


class RequestIDMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope.get("headers", [])).get(HEADER, b"").decode().strip()
        request_id = incoming or uuid.uuid4().hex
        token = request_id_ctx.set(request_id)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = dict(message.get("headers", []))
                headers[HEADER] = request_id.encode()
                message["headers"] = list(headers.items())
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            request_id_ctx.reset(token)


# -- request body size ------------------------------------------------------------------------

DEFAULT_BODY_LIMIT = 1024 * 1024  # JSON the API accepts is small; 1 MiB is generous
WEBHOOK_BODY_LIMIT = 256 * 1024  # provider events; read whole to check their signature
# Multipart artwork upload through the API. A variant's file is capped at
# catalog.router.MAX_INLINE_ARTWORK_BYTES (plus multipart framing): bigger ones go straight to
# storage with an upload grant. A product's print file has no grant path yet, so that route
# keeps the storage ceiling (shared.storage.r2.MAX_BYTES, 100 MiB) plus framing.
ARTWORK_BODY_LIMIT = 12 * 1024 * 1024
PRODUCT_ARTWORK_BODY_LIMIT = 101 * 1024 * 1024

BODY_LIMIT_RULES: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"^/api/v1/webhooks(/|$)"), WEBHOOK_BODY_LIMIT),
    (re.compile(r"^/api/v1/catalog/variants/[^/]+/artwork$"), ARTWORK_BODY_LIMIT),
    (re.compile(r"^/api/v1/catalog/products/[^/]+/artwork$"), PRODUCT_ARTWORK_BODY_LIMIT),
)


class _BodyTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    """Refuse a request body over its limit with a 413 in the error envelope, without ever
    holding more than the limit in memory.

    An honest client is refused from its Content-Length before a byte is read. A chunked body,
    or a client that lies about its length, is counted as it streams. The 413 is sent the moment
    the limit is crossed and everything the app does afterwards is dropped: FastAPI turns an
    exception raised while reading a body into its own 400, which must not win.

    Pure ASGI, innermost of the user middleware, so CORS, security headers and the request id
    still decorate the 413."""

    def __init__(
        self,
        app: ASGIApp,
        default: int = DEFAULT_BODY_LIMIT,
        rules: tuple[tuple[re.Pattern[str], int], ...] = BODY_LIMIT_RULES,
    ) -> None:
        self.app = app
        self.default = default
        self.rules = rules

    def limit_for(self, path: str) -> int:
        for pattern, limit in self.rules:
            if pattern.match(path):
                return limit
        return self.default

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self.limit_for(scope.get("path", ""))
        declared = dict(scope.get("headers", [])).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            await self._refuse(send, limit)
            return

        seen = 0
        refused = False

        async def counting_receive() -> Message:
            nonlocal seen, refused
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    if not refused:
                        refused = True
                        await self._refuse(send, limit)
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            if not refused:  # after our 413 the app's own reply (if any) is dropped
                await send(message)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except Exception:
            if not refused:
                raise

    @staticmethod
    async def _refuse(send: Send, limit: int) -> None:
        body = ErrorResponse(
            error=ErrorDetail(
                code="payload_too_large",
                message="The request body is too large",
                meta={"max_bytes": limit},
            )
        ).model_dump_json()
        raw = body.encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(raw)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": raw})
