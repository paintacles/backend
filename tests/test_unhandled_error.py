"""An exception nothing handled becomes a 500 in the error envelope, inside the CORS layer.

Starlette's own reply to one has no CORS headers, so a browser reports a lost connection for what
was a server error.
"""

import logging

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import ClientDisconnect
from starlette.types import Message

import main
from core.middleware import BodyLimitMiddleware, RequestIDMiddleware, UnhandledErrorMiddleware

ORIGIN = "https://shop.example"


class Boom(RuntimeError):
    pass


def stack() -> FastAPI:
    """The layers in main.py's order, around routes that fail."""
    app = FastAPI()

    @app.get("/boom")
    async def boom():
        raise Boom("simulated")

    @app.get("/ok")
    async def ok():
        return {"ok": True}

    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        CORSMiddleware, allow_origins=[ORIGIN], allow_credentials=True, allow_methods=["GET"]
    )
    app.add_middleware(RequestIDMiddleware)
    return app


@pytest.fixture
def captured(monkeypatch):
    seen: list[BaseException] = []
    monkeypatch.setattr("core.middleware.sentry_sdk.capture_exception", seen.append)
    return seen


async def get(app, path, **headers):
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://t"
    ) as c:
        return await c.get(path, headers=headers)


async def test_the_500_is_the_error_envelope(captured):
    response = await get(stack(), "/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "no-store"


async def test_the_500_carries_cors_and_the_request_id(captured):
    response = await get(stack(), "/boom", Origin=ORIGIN, **{"X-Request-ID": "abc123"})
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["x-request-id"] == "abc123"


async def test_the_error_is_logged_with_its_traceback_and_sent_to_sentry(captured, caplog):
    with caplog.at_level(logging.ERROR, logger="paintacles.request"):
        await get(stack(), "/boom")
    assert [type(e) for e in captured] == [Boom]
    record = next(r for r in caplog.records if r.name == "paintacles.request")
    assert record.exc_info and record.exc_info[0] is Boom
    assert "GET /boom" in record.getMessage()


async def test_a_good_request_is_untouched(captured):
    response = await get(stack(), "/ok", Origin=ORIGIN)
    assert response.status_code == 200
    assert captured == []


async def test_a_response_already_under_way_cannot_be_replaced(captured):
    sent: list[Message] = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise Boom("after the headers")

    async def send(message: Message) -> None:
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": "/stream", "headers": []}
    with pytest.raises(Boom):
        await UnhandledErrorMiddleware(app)(scope, None, send)
    assert [m["status"] for m in sent] == [200]  # no second response was started
    assert [type(e) for e in captured] == [Boom]


async def test_a_client_that_left_is_not_answered_or_reported(captured):
    async def app(scope, receive, send):
        raise ClientDisconnect

    async def send(message: Message) -> None:
        raise AssertionError("nothing should be sent")

    scope = {"type": "http", "method": "POST", "path": "/x", "headers": []}
    with pytest.raises(ClientDisconnect):
        await UnhandledErrorMiddleware(app)(scope, None, send)
    assert captured == []


def test_the_real_app_puts_it_inside_cors_and_outside_the_body_limit():
    order = [m.cls for m in main.app.user_middleware]  # outermost first
    assert (
        order.index(CORSMiddleware)
        < order.index(UnhandledErrorMiddleware)
        < order.index(BodyLimitMiddleware)
    )


async def test_the_real_app_answers_an_unhandled_error_with_the_envelope(client, captured):
    async def boom():
        raise Boom("simulated")

    main.app.add_api_route("/__boom", boom)
    route = main.app.router.routes[-1]
    try:
        response = await client.get("/__boom")
    finally:
        main.app.router.routes.remove(route)
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.headers["x-request-id"]
    assert [type(e) for e in captured] == [Boom]
