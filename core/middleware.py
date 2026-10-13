"""Request-id middleware (pure ASGI — no BaseHTTPMiddleware edge cases).

Accepts an inbound `X-Request-ID` or mints one; echoes it back and binds it
for the logging contextvar so every line in the request is correlatable.
"""

import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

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
