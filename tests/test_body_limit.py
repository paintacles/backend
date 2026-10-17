"""Request bodies have a ceiling, enforced before the app holds more than that in memory."""

import json

import pytest

from core.middleware import (
    ARTWORK_BODY_LIMIT,
    DEFAULT_BODY_LIMIT,
    WEBHOOK_BODY_LIMIT,
    BodyLimitMiddleware,
)
from domains.catalog.router import MAX_INLINE_ARTWORK_BYTES
from shared.storage import r2

JSON = {"Content-Type": "application/json"}
WEBHOOK = "/api/v1/webhooks/test"
PRODUCTS = "/api/v1/catalog/products"
KIB = 1024
MIB = 1024 * 1024


def padded(size: int) -> bytes:
    """A JSON object of exactly `size` bytes."""
    overhead = len(json.dumps({"p": ""}, separators=(",", ":")))
    return json.dumps({"p": "x" * (size - overhead)}, separators=(",", ":")).encode()


def is_413(response) -> bool:
    return response.status_code == 413 and response.json()["error"]["code"] == "payload_too_large"


# -- through the real app -----------------------------------------------------------------------


async def test_an_oversized_json_body_is_refused_before_auth_or_routing(client):
    response = await client.post(PRODUCTS, content=padded(DEFAULT_BODY_LIMIT + 1), headers=JSON)
    assert is_413(response)
    assert response.json()["error"]["meta"] == {"max_bytes": DEFAULT_BODY_LIMIT}


async def test_a_body_at_the_limit_gets_past_the_gate(client):
    response = await client.post(PRODUCTS, content=padded(DEFAULT_BODY_LIMIT), headers=JSON)
    assert response.status_code == 401  # on to authentication, not a 413


async def test_webhooks_have_a_smaller_ceiling(client):
    assert is_413(await client.post(WEBHOOK, content=padded(WEBHOOK_BODY_LIMIT + 1), headers=JSON))
    ok = await client.post(WEBHOOK, content=padded(WEBHOOK_BODY_LIMIT - 1000), headers=JSON)
    assert ok.status_code == 202


async def test_a_chunked_body_with_no_length_is_counted_as_it_streams(client):
    async def chunks():
        for _ in range(DEFAULT_BODY_LIMIT // (64 * KIB) + 2):
            yield b"x" * (64 * KIB)

    response = await client.post(PRODUCTS, content=chunks(), headers=JSON)
    assert "content-length" not in response.request.headers
    assert is_413(response)


async def test_a_client_that_understates_its_length_is_still_stopped(client):
    response = await client.post(
        PRODUCTS,
        content=padded(DEFAULT_BODY_LIMIT + 5000),
        headers={**JSON, "Content-Length": "10"},
    )
    assert is_413(response)


async def test_the_refusal_still_carries_the_request_id_and_security_headers(client):
    response = await client.post(
        PRODUCTS, content=padded(DEFAULT_BODY_LIMIT + 1), headers={**JSON, "X-Request-ID": "rid-9"}
    )
    assert is_413(response)
    assert response.headers["x-request-id"] == "rid-9"
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_a_refused_flutterwave_post_is_not_signature_checked_or_stored(client):
    response = await client.post(
        "/api/v1/webhooks/flutterwave", content=padded(WEBHOOK_BODY_LIMIT + 1), headers=JSON
    )
    assert is_413(response)  # refused before the HMAC is even computed over it


# -- artwork uploads ----------------------------------------------------------------------------


def multipart(size: int):
    return {"file": ("a.png", b"\x89PNG\r\n\x1a\n" + b"0" * size, "image/png")}


async def test_a_variant_file_over_the_direct_ceiling_is_pointed_at_the_grant(
    client, admin_headers
):
    url = "/api/v1/catalog/variants/00000000-0000-0000-0000-000000000001/artwork"
    response = await client.post(
        url, files=multipart(MAX_INLINE_ARTWORK_BYTES), headers=admin_headers
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "artwork_rejected"
    assert "upload-grant" in response.json()["error"]["message"]


async def test_a_variant_upload_far_over_the_ceiling_never_reaches_the_route(client, admin_headers):
    url = "/api/v1/catalog/variants/00000000-0000-0000-0000-000000000001/artwork"
    response = await client.post(
        url, files=multipart(ARTWORK_BODY_LIMIT + MIB), headers=admin_headers
    )
    assert is_413(response)


async def test_a_product_print_file_over_the_direct_ceiling_is_pointed_at_the_grant(
    client, admin_headers
):
    url = "/api/v1/catalog/products/00000000-0000-0000-0000-000000000001/artwork?placement=front"
    response = await client.post(
        url, files=multipart(MAX_INLINE_ARTWORK_BYTES), headers=admin_headers
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "artwork_rejected"
    assert "upload-grant" in response.json()["error"]["message"]
    assert "product_id" in response.json()["error"]["message"]


async def test_a_product_upload_far_over_the_ceiling_never_reaches_the_route(client, admin_headers):
    url = "/api/v1/catalog/products/00000000-0000-0000-0000-000000000001/artwork?placement=front"
    response = await client.post(
        url, files=multipart(ARTWORK_BODY_LIMIT + MIB), headers=admin_headers
    )
    assert is_413(response)


def test_the_body_limits_agree_with_the_file_limits_they_frame():
    assert MAX_INLINE_ARTWORK_BYTES < ARTWORK_BODY_LIMIT <= MAX_INLINE_ARTWORK_BYTES + 4 * MIB
    assert ARTWORK_BODY_LIMIT < r2.MAX_BYTES  # bigger files take the grant, which skips the API
    assert WEBHOOK_BODY_LIMIT < DEFAULT_BODY_LIMIT


# -- the middleware on its own ------------------------------------------------------------------


async def run(app, *, headers=(), chunks=(b"x" * 100,), path="/x"):
    """Drive the ASGI app by hand; returns the messages it sent."""
    sent = []
    pending = list(chunks)

    async def receive():
        if pending:
            chunk = pending.pop(0)
            return {"type": "http.request", "body": chunk, "more_body": bool(pending)}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "path": path, "method": "POST", "headers": list(headers)}
    await app(scope, receive, send)
    return sent


async def reads_everything(scope, receive, send):
    while (await receive())["type"] == "http.request":
        pass
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def statuses(sent):
    return [m["status"] for m in sent if m["type"] == "http.response.start"]


async def test_a_declared_length_over_the_limit_is_refused_without_calling_the_app():
    called = []

    async def app(scope, receive, send):
        called.append(1)

    sent = await run(
        BodyLimitMiddleware(app, default=50), headers=[(b"content-length", b"51")], chunks=()
    )
    assert statuses(sent) == [413] and called == []


async def test_a_streamed_overrun_yields_exactly_one_413_even_if_the_app_answers_too():
    async def app(scope, receive, send):
        try:
            while (await receive())["type"] == "http.request":
                pass
        except Exception:  # noqa: BLE001 - FastAPI turns a body read failure into its own 400
            await send({"type": "http.response.start", "status": 400, "headers": []})
            await send({"type": "http.response.body", "body": b"parse error"})

    sent = await run(BodyLimitMiddleware(app, default=150), chunks=[b"x" * 100] * 3)
    assert statuses(sent) == [413]
    assert not any(m.get("body") == b"parse error" for m in sent)


async def test_an_app_that_lets_the_overrun_escape_does_not_crash_the_server():
    async def app(scope, receive, send):
        while (await receive())["type"] == "http.request":
            pass

    sent = await run(BodyLimitMiddleware(app, default=150), chunks=[b"x" * 100] * 3)
    assert statuses(sent) == [413]


async def test_a_body_within_the_limit_passes_untouched():
    sent = await run(BodyLimitMiddleware(reads_everything, default=300), chunks=[b"x" * 100] * 3)
    assert statuses(sent) == [200]


async def test_real_errors_from_the_app_are_not_swallowed():
    async def app(scope, receive, send):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await run(BodyLimitMiddleware(app, default=300))


async def test_a_garbled_content_length_falls_back_to_counting():
    sent = await run(
        BodyLimitMiddleware(reads_everything, default=150),
        headers=[(b"content-length", b"abc")],
        chunks=[b"x" * 100] * 3,
    )
    assert statuses(sent) == [413]


async def test_other_scope_types_pass_straight_through():
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    middleware = BodyLimitMiddleware(app, default=1)
    await middleware({"type": "lifespan"}, None, None)
    assert seen == ["lifespan"]


def test_the_longest_matching_rule_decides_and_everything_else_gets_the_default():
    middleware = BodyLimitMiddleware(None)
    assert middleware.limit_for("/api/v1/webhooks/printify") == WEBHOOK_BODY_LIMIT
    assert middleware.limit_for("/api/v1/webhooks") == WEBHOOK_BODY_LIMIT
    assert middleware.limit_for("/api/v1/webhooksX") == DEFAULT_BODY_LIMIT
    assert middleware.limit_for("/api/v1/catalog/variants/abc/artwork") == ARTWORK_BODY_LIMIT
    assert middleware.limit_for("/api/v1/catalog/variants/abc/artwork/x") == DEFAULT_BODY_LIMIT
    assert middleware.limit_for("/api/v1/catalog/products/abc/artwork") == ARTWORK_BODY_LIMIT
    assert middleware.limit_for("/api/v1/orders") == DEFAULT_BODY_LIMIT
