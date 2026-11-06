"""Paintacles API entrypoint — composition root only, no business logic.

Principles: API-first (every domain mounted under /api/v1), fail closed
(CORS allowlist, deny-by-default), instrumentation as product (request ids,
security headers, JSON logs, Sentry, readiness probe).
"""

import os
from pathlib import Path

import sentry_sdk
from fastapi import FastAPI, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from sqlalchemy import text
from starlette.staticfiles import StaticFiles

from core.boot import run_boot_checks
from core.config import ENV, ConfigError, cors_origin_regex
from core.db import engine
from core.errors import AppError, app_error_handler, validation_error_handler
from core.headers import SecureHeadersMiddleware
from core.landing import landing_html
from core.logging import configure as configure_logging
from core.logging import get_logger
from core.middleware import BodyLimitMiddleware, RequestIDMiddleware, UnhandledErrorMiddleware
from core.rate_limit import (
    STORAGE_SOURCE,
    RateLimitExceeded,
    limiter,
    rate_limit_handler,
    shared_limiter,
)
from core.sentry import scrub_event
from domains.account.router import router as account_router
from domains.admin.auth_router import router as admin_auth_router
from domains.admin.console_router import router as admin_console_router
from domains.admin.router import router as admin_router
from domains.admin.team_router import router as admin_team_router
from domains.analytics.router import router as analytics_router
from domains.analytics.visit_router import router as analytics_visit_router
from domains.billing.router import router as billing_router
from domains.catalog.highlight_router import router as highlight_router
from domains.catalog.recommendation_router import router as recommendation_router
from domains.catalog.router import router as catalog_router
from domains.customers.router import router as customers_router
from domains.fulfillment.router import router as fulfillment_router
from domains.integrations.pinterest.router import router as pinterest_router
from domains.inventory.router import router as inventory_router
from domains.mcp.router import router as mcp_router
from domains.meta.router import router as meta_router
from domains.notify.router import router as notify_router
from domains.ops.router import router as ops_router
from domains.orders.router import router as orders_router
from domains.payments.admin_router import router as payments_admin_router
from domains.payments.router import router as payments_router
from domains.promotions.router import admin_router as promotions_admin_router
from domains.promotions.router import customer_router as promotions_customer_router
from domains.quotes.admin_router import router as quotes_admin_router
from domains.quotes.router import router as quotes_router
from domains.reviews.admin_router import router as reviews_admin_router
from domains.reviews.router import router as reviews_router
from domains.webhooks.router import router as webhooks_router
from domains.wishlist.router import router as wishlist_router

configure_logging(os.getenv("LOG_LEVEL", "INFO"))
log = get_logger("paintacles.main")

# Fail closed at boot: production refuses to start with a critical setting missing or
# inconsistent (core/boot.py); every other environment logs the same problems as warnings.
run_boot_checks()

if dsn := os.getenv("SENTRY_DSN", ""):
    sentry_sdk.init(
        dsn=dsn,
        environment=ENV,
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1")),
        # Card routes: nothing from a request body or a stack frame may be shipped.
        send_default_pii=False,
        max_request_body_size="never",
        include_local_variables=False,
        before_send=scrub_event,
    )
    log.info("sentry enabled")
else:
    log.warning("SENTRY_DSN unset — exception reporting disabled")

# The interactive docs and the schema behind them are for development and staging only: in
# production the API's surface is not advertised (the endpoints themselves are unchanged).
_docs_enabled = ENV != "production"
app = FastAPI(
    title="Paintacles API",
    version="0.1.0",
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)

if shared_limiter is not limiter:
    log.info(
        "rate limits for auth, checkout, card and webhooks are shared through Redis (from %s)",
        STORAGE_SOURCE,
    )
elif ENV == "production":
    log.warning(
        "no shared Redis for rate limits (set TASK_BROKER_URL or RATE_LIMIT_STORAGE_URI to "
        "a non-local redis:// or rediss:// URL): limits count per process, which on "
        "serverless means per instance (approximate, not a hard ceiling)"
    )
app.add_exception_handler(RateLimitExceeded, rate_limit_handler)  # type: ignore[arg-type] # pyright: ignore[reportArgumentType]
app.add_exception_handler(AppError, app_error_handler)  # pyright: ignore[reportArgumentType]
app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type] # pyright: ignore[reportArgumentType]

origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
try:
    origin_regex = cors_origin_regex()
except ConfigError:
    origin_regex = None  # an unsafe pattern is refused: the boot check has already reported it
# Added first, so it is the innermost user middleware: its 413 still gets CORS, security
# headers and the request id from the layers added after it.
app.add_middleware(BodyLimitMiddleware)
# Just outside the body limit and inside CORS, so the 500 for an unhandled error carries the CORS
# headers; without them a browser cannot read it and reports a lost connection.
app.add_middleware(UnhandledErrorMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,  # empty allowlist = no cross-origin access
    allow_origin_regex=origin_regex,  # frontend preview deploys; on in production only by choice
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
)
app.add_middleware(SecureHeadersMiddleware)
app.add_middleware(RequestIDMiddleware)

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_FAVICON_ICO = _STATIC_DIR / "favicon.ico"
_FAVICON_SVG = _STATIC_DIR / "favicon.svg"
_ROBOTS_TXT = (
    "User-agent: Pinterestbot\n"
    "Allow: /api/v1/integrations/pinterest/feed.xml\n"
    "User-agent: *\n"
    "Disallow: /\n"
)

if _STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


@app.get("/", include_in_schema=False, response_class=HTMLResponse)
def landing() -> HTMLResponse:
    """Serve the public backend landing HTML page."""
    return HTMLResponse(landing_html(), headers={"Cache-Control": "public, max-age=300"})


@app.get("/robots.txt", include_in_schema=False, response_class=PlainTextResponse)
@app.get("/robot.txt", include_in_schema=False, response_class=PlainTextResponse)
def robots() -> PlainTextResponse:
    """Serve robots.txt disallowing web crawler indexing."""
    return PlainTextResponse(_ROBOTS_TXT, headers={"Cache-Control": "public, max-age=86400"})


@app.get("/favicon.ico", include_in_schema=False, response_class=FileResponse)
def favicon_ico() -> Response:
    """Serve the binary favicon.ico asset if present."""
    if not _FAVICON_ICO.is_file():
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    return FileResponse(
        _FAVICON_ICO,
        media_type="image/x-icon",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/favicon.svg", include_in_schema=False, response_class=FileResponse)
def favicon_svg() -> Response:
    """Serve the vector favicon.svg asset if present."""
    if not _FAVICON_SVG.is_file():
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    return FileResponse(
        _FAVICON_SVG,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Liveness probe reporting process health."""
    return {"status": "ok"}


@app.get("/ready", tags=["health"])
async def ready(response: Response) -> dict[str, str]:
    """Readiness probe verifying database connectivity."""
    try:
        async with engine.connect() as conn:
            _ = await conn.execute(text("SELECT 1"))
    except Exception:
        log.exception("readiness db check failed")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready"}
    return {"status": "ready"}


app.include_router(catalog_router, prefix="/api/v1")
app.include_router(recommendation_router, prefix="/api/v1")
app.include_router(highlight_router, prefix="/api/v1")
app.include_router(admin_auth_router, prefix="/api/v1")
app.include_router(admin_team_router, prefix="/api/v1")
app.include_router(admin_console_router, prefix="/api/v1")
app.include_router(analytics_router, prefix="/api/v1")
app.include_router(analytics_visit_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(customers_router, prefix="/api/v1")
app.include_router(promotions_customer_router, prefix="/api/v1")
app.include_router(promotions_admin_router, prefix="/api/v1")
app.include_router(notify_router, prefix="/api/v1")
app.include_router(account_router, prefix="/api/v1")
app.include_router(meta_router, prefix="/api/v1")
app.include_router(orders_router, prefix="/api/v1")
app.include_router(wishlist_router, prefix="/api/v1")
app.include_router(quotes_router, prefix="/api/v1")
app.include_router(quotes_admin_router, prefix="/api/v1")
app.include_router(reviews_router, prefix="/api/v1")
app.include_router(reviews_admin_router, prefix="/api/v1")
# Admin first: the literal /payments/admin/... must win over /payments/{payment_id}/...
app.include_router(payments_admin_router, prefix="/api/v1")
app.include_router(payments_router, prefix="/api/v1")
app.include_router(billing_router, prefix="/api/v1")
app.include_router(inventory_router, prefix="/api/v1")
app.include_router(fulfillment_router, prefix="/api/v1")
app.include_router(pinterest_router, prefix="/api/v1")
app.include_router(mcp_router, prefix="/api/v1")
app.include_router(webhooks_router, prefix="/api/v1")
app.include_router(ops_router)  # /internal/* — unversioned ops surface
