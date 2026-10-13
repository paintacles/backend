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
