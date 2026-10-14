"""Order I/O contracts. Totals flow one way only (outward); the
Idempotency-Key header is required on checkout and validated at the route.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CartItemAdd(BaseModel):
    variant_id: UUID
    quantity: int = Field(..., ge=1, le=99)


class CartItemResponse(BaseModel):
    id: UUID
    variant_id: UUID
    quantity: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CartResponse(BaseModel):
    id: UUID
    customer_id: UUID
    status: str
    items: list[CartItemResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CheckoutRequest(BaseModel):
    cart_id: UUID
    address_id: UUID
    currency: str = Field("USD", min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")


class OrderItemResponse(BaseModel):
    id: UUID
    variant_id: UUID | None
    sku: str
    title: str
    quantity: int
    unit_minor: int

    model_config = ConfigDict(from_attributes=True)


class OrderEventResponse(BaseModel):
    id: UUID
    kind: str
    amount_minor: int | None
    actor: str
    meta: dict
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OrderResponse(BaseModel):
    id: UUID
    order_number: str
    customer_id: UUID
    status: str
    total_minor: int
    currency: str
    provider: str
    shipping_address: dict
    price_breakdown: dict
    items: list[OrderItemResponse] = Field(default_factory=list)
    events: list[OrderEventResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# -- customer projection of the event ledger -------------------------------------------
# The ledger is append-only and attributable, so it records admin identities, written
# decision reasons and provider detail. Customers get a projection built from an
# ALLOWLIST: an event type nobody has approved for customers stays hidden, so a new
# internal note can never leak by default. Admin routes keep the full ledger.
_CUSTOMER_ADJUSTMENTS: dict[str, tuple[str, ...]] = {
    "refund_requested": ("refund_requested", "amount_minor", "reason"),
    "refund_request_cancelled": ("refund_request_cancelled",),
    "refund_approved": ("refund_approved", "amount_minor"),
    "refund_rejected": ("refund_rejected",),
    "delivered": ("delivered",),
    "fulfillment_cancelled": ("fulfillment_cancelled",),
}


def _customer_actor(actor: str) -> str:
    if actor.startswith("customer:"):
        return actor  # their own action, their own id
    return "staff" if actor.startswith("admin:") else "system"


def _customer_event(event: OrderEventResponse) -> OrderEventResponse | None:
    if event.kind != "adjustment":
        return event.model_copy(update={"actor": _customer_actor(event.actor), "meta": {}})
    for key, allowed in _CUSTOMER_ADJUSTMENTS.items():
        if key in event.meta:
            meta = {k: event.meta[k] for k in allowed if k in event.meta}
            return event.model_copy(update={"actor": _customer_actor(event.actor), "meta": meta})
    return None


def customer_view(order: object) -> OrderResponse:
    """The order as its customer may see it (events projected, see above)."""
    full = OrderResponse.model_validate(order)
    shown = [e for e in map(_customer_event, full.events) if e is not None]
    return full.model_copy(update={"events": shown})
