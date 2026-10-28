"""Contracts for the admin console's cross-domain screens: orders, customer support actions,
the dashboard and background-job health."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from domains.orders.schemas import OrderGift


class AdminOrderSummary(BaseModel):
    id: UUID
    order_number: str
    status: str
    currency: str
    total_minor: int
    customer_id: UUID
    customer_email: str
    fulfillment_release_at: datetime | None
    is_gift: bool = False
    gift_recipient_email: str | None = None  # masked: staff never need the whole address
    created_at: datetime


class AdminOrderEvent(BaseModel):
    kind: str
    amount_minor: int | None
    actor: str
    meta: dict
    created_at: datetime


class AdminOrderItem(BaseModel):
    sku: str
    title: str
    quantity: int
    unit_minor: int
    cost_minor: int | None
    cost_currency: str | None


class AdminPayment(BaseModel):
    id: UUID
    status: str
    amount_minor: int
    currency: str
    provider: str
    provider_ref: str | None
    failure_code: str | None
    created_at: datetime


class AdminRefundRow(BaseModel):
    id: UUID
    payment_id: UUID
    amount_minor: int
    reason: str
    status: str
    requested_by: str
    decided_by: str | None
    created_at: datetime


class AdminShipment(BaseModel):
    status: str
    provider: str
    provider_order_id: str
    carrier: str | None
    tracking_number: str | None
    tracking_url: str | None


class AdminOrderDetail(BaseModel):
    """Everything about one order: unlike the customer's view it shows the routing provider and
    rationale, the full price breakdown, the whole event ledger with actors, payments, refund
    requests and the shipment. Reading it discloses the recipient's phone, which is logged."""

    id: UUID
    order_number: str
    status: str
    currency: str
    total_minor: int
    provider: str
    fulfillment_release_at: datetime | None
    customer_id: UUID
    customer_email: str
    shipping_address: dict
    gift: OrderGift
    # A paid gift order past its refund hold that the owner has not sent to print yet.
    awaiting_owner: bool = False
    price_breakdown: dict
    items: list[AdminOrderItem]
    events: list[AdminOrderEvent]
    payments: list[AdminPayment]
    refund_requests: list[AdminRefundRow]
    shipment: AdminShipment | None
    invoice_number: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DashboardResponse(BaseModel):
    window_days: int
    orders_by_status: dict[str, int]
    paid_total_minor_by_currency: dict[str, int]
    new_customers: int
    held_orders: int
    paid_awaiting_release: int
    open_refund_requests: int
    open_payment_reviews: int
    dead_letters: int
    pending_tasks: int


class DeadLetterRow(BaseModel):
    id: UUID
    task_name: str
    dedupe_key: str
    attempts: int
    last_error: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SuppressionRow(BaseModel):
    id: UUID
    email: str
    reason: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_validator("reason", mode="before")
    @classmethod
    def _reason_value(cls, value: object) -> object:
        """Extract enum string value if value is an Enum member.

        :param value: Input reason object or enum.
        :return: String value or original object.
        """
        return getattr(value, "value", value)


class OutboxSummary(BaseModel):
    by_status: dict[str, int]
    oldest_pending_at: datetime | None
