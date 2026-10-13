"""Paintacles API entrypoint.

Skeleton wiring only: creates the FastAPI app and mounts one router per
domain under /api/v1. No business logic lives here (principles: API-first,
one capability consistent across surfaces).
"""

from fastapi import FastAPI

from domains.catalog.router import router as catalog_router
from domains.customers.router import router as customers_router
from domains.fulfillment.router import router as fulfillment_router
from domains.inventory.router import router as inventory_router
from domains.orders.router import router as orders_router
from domains.payments.router import router as payments_router
from domains.webhooks.router import router as webhooks_router

app = FastAPI(title="Paintacles API", version="0.1.0")


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(catalog_router, prefix="/api/v1")
app.include_router(customers_router, prefix="/api/v1")
app.include_router(orders_router, prefix="/api/v1")
app.include_router(payments_router, prefix="/api/v1")
app.include_router(inventory_router, prefix="/api/v1")
app.include_router(fulfillment_router, prefix="/api/v1")
app.include_router(webhooks_router, prefix="/api/v1")
