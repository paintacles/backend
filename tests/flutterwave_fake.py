"""In-memory Flutterwave v4 for adapter tests (httpx2.MockTransport).

Scriptable per route; records every request so tests can assert headers,
idempotency keys and, importantly, that no plaintext card data was sent.
"""

import json
from collections.abc import Callable

import httpx2

from core.config import FlutterwaveSettings
from domains.payments.flutterwave.auth import FlutterwaveTokenManager
from domains.payments.flutterwave.client import FlutterwaveClient
from domains.payments.flutterwave.crypto import AESEncryptor

KEY_B64 = "YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWE="  # 32 x "a"


def make_settings(
    scenario_key: str | None = None,
    redirect_url: str | None = "https://shop.example.com/return",
    env: str = "sandbox",
) -> FlutterwaveSettings:
    return FlutterwaveSettings(
        env=env,
        base_url="https://flw.test",
        token_url="https://idp.test/token",
        client_id="test-client",
        client_secret="test-client-secret",
        encryption_keys=(KEY_B64,),
        webhook_secret="whsec_test",
        redirect_url=redirect_url,
        scenario_key=scenario_key,
    )


class FakeFlutterwave:
    """Route table: (METHOD, path-prefix) -> handler(request, body) -> httpx2.Response | dict."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.bodies: list[dict | None] = []
        self.token_requests = 0
        self.routes: dict[tuple[str, str], Callable] = {}
        self.token_status = 200

    def on(self, method: str, path: str, handler: Callable | dict, status: int = 200) -> None:
        if isinstance(handler, httpx2.Response):
            template = handler

            def handler(request, body, _t=template):
                return httpx2.Response(_t.status_code, content=_t.content, headers=_t.headers)

        elif isinstance(handler, dict):
            payload = handler

            def handler(request, body, _p=payload, _s=status):
                return httpx2.Response(_s, json=_p)

        self.routes[(method, path)] = handler

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == "https://idp.test/token":
            self.token_requests += 1
            if self.token_status != 200:
                return httpx2.Response(self.token_status, json={"error": "invalid_client"})
            return httpx2.Response(
                200, json={"access_token": f"tok-{self.token_requests}", "expires_in": 600}
            )
        body = json.loads(request.content) if request.content else None
        self.requests.append(request)
        self.bodies.append(body)
        path = request.url.path + (f"?{request.url.query.decode()}" if request.url.query else "")
        for (method, prefix), handler in self.routes.items():
            if request.method == method and path.startswith(prefix):
                result = handler(request, body)
                return result
        return httpx2.Response(404, json={"status": "failed", "error": {"code": "10404"}})

    def build(self, scenario_key: str | None = None, sleep=None, **settings_kw):
        settings = make_settings(scenario_key, **settings_kw)
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(self))
        tokens = FlutterwaveTokenManager(settings, http)

        async def _no_sleep(_: float) -> None:
            return None

        client = FlutterwaveClient(settings, tokens, http, sleep=sleep or _no_sleep)
        return settings, tokens, client

    def provider(self, scenario_key: str | None = None, **settings_kw):
        from domains.payments.flutterwave.provider import FlutterwaveProvider

        settings, _, client = self.build(scenario_key, **settings_kw)
        return FlutterwaveProvider(settings, client, AESEncryptor(KEY_B64))


def _body(payload: object) -> bytes:
    # Decimal-aware: tests build payloads with Decimal; the wire carries JSON numbers.
    return json.dumps(payload, default=float).encode()


def ok(data: dict | list, status: int = 200) -> httpx2.Response:
    return httpx2.Response(
        status,
        content=_body({"status": "success", "message": "ok", "data": data}),
        headers={"Content-Type": "application/json"},
    )


def err(status: int, code: str, type_: str = "ERR", message: str = "bad") -> httpx2.Response:
    return httpx2.Response(
        status,
        json={"status": "failed", "error": {"type": type_, "code": code, "message": message}},
    )


def raw_json(status: int, text: str) -> httpx2.Response:
    """Response with exact JSON text (to prove Decimal parsing of numbers)."""
    return httpx2.Response(
        status, content=text.encode(), headers={"Content-Type": "application/json"}
    )
