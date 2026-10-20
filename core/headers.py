"""HTTP security headers via the `secure` package (verified against v2 API).

Built explicitly — no presets, no CSP (a preset CSP would break /docs).
Applied by pure-ASGI middleware reading the `.headers` mapping.
"""

from secure import (
    CrossOriginOpenerPolicy,
    PermissionsPolicy,
    ReferrerPolicy,
    Secure,
    Server,
    StrictTransportSecurity,
    XContentTypeOptions,
    XFrameOptions,
)
from starlette.types import ASGIApp, Message, Receive, Scope, Send

secure_headers = Secure(
    hsts=StrictTransportSecurity(),
    xcto=XContentTypeOptions(),
    xfo=XFrameOptions().deny(),
    referrer=ReferrerPolicy().strict_origin_when_cross_origin(),
    coop=CrossOriginOpenerPolicy().same_origin(),
    permissions=PermissionsPolicy(),
    server=Server().set("paintacles"),
)

_HEADERS: dict[str, str] = dict(secure_headers.headers)

# Money surfaces carry 3DS URLs, invoices and card metadata: never cacheable by
# browsers, proxies or CDNs.
_NO_STORE_PREFIXES = ("/api/v1/payments", "/api/v1/billing")


class SecureHeadersMiddleware:
    """Set security headers on every response. No exempts, no branches."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        no_store = scope.get("path", "").startswith(_NO_STORE_PREFIXES)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = dict(message.get("headers", []))
                for name, value in _HEADERS.items():
                    headers[name.lower().encode()] = value.encode()
                if no_store:
                    headers[b"cache-control"] = b"no-store"
                message["headers"] = list(headers.items())
            await send(message)

        await self.app(scope, receive, send_with_headers)
