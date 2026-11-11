"""Order I/O contracts. Totals flow one way only (outward); the
Idempotency-Key header is required on checkout and validated at the route.
"""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from domains.customers.schemas import EMAIL_PATTERN, AddressCreate
from domains.orders.models import GIFT_MESSAGE_MAX
from domains.promotions.schemas import AppliedPromotion
from shared import geo
from shared.notify import mask_email
from shared.text import clean_text
from shared.validation import field_error


class CartItemAdd(BaseModel):
    variant_id: UUID
    quantity: int = Field(..., ge=1, le=99)


class CartLine(BaseModel):
    """A cart line held by the browser before sign-in: just the variant and how many."""

    variant_id: UUID
    quantity: int = Field(..., ge=1, le=99)


class CartMergeRequest(BaseModel):
    items: list[CartLine] = Field(..., min_length=1, max_length=50)


class CartPreviewRequest(CartMergeRequest):
    currency: str = Field("USD", min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")


class CartItemSet(BaseModel):
    quantity: int = Field(..., ge=1, le=99)


def _blank_to_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


class GiftUpdate(BaseModel):
    """The cart's gift details, replaced as a whole. Free text is cleaned of control
    characters before it is measured. Nothing here can change a price."""

    is_gift: bool
    message: str | None = Field(None, max_length=GIFT_MESSAGE_MAX)
    recipient_name: str | None = Field(None, max_length=80)
    recipient_email: str | None = Field(None, min_length=3, max_length=320, pattern=EMAIL_PATTERN)

    @field_validator("message", mode="before")
    @classmethod
    def _message(cls, value: object) -> object:
        return _blank_to_none(
            clean_text(value, multiline=True) if isinstance(value, str) else value
        )

    @field_validator("recipient_name", mode="before")
    @classmethod
    def _name(cls, value: object) -> object:
        return _blank_to_none(clean_text(value) if isinstance(value, str) else value)

    @field_validator("recipient_email", mode="before")
    @classmethod
    def _email(cls, value: object) -> object:
        return _blank_to_none(value.strip().lower() if isinstance(value, str) else value)

    @model_validator(mode="after")
    def _only_when_gift(self) -> Self:
        if not self.is_gift and (self.message or self.recipient_name or self.recipient_email):
            raise ValueError("gift details need is_gift to be true")
        return self


class Gift(BaseModel):
    """The gift details as the cart holds them (the customer's own draft, email included)."""

    is_gift: bool = False
    message: str | None = None
    recipient_name: str | None = None
    recipient_email: str | None = None


class OrderGift(Gift):
    """On an order the recipient's email is always masked, for the customer and for staff."""

    @field_validator("recipient_email")
    @classmethod
    def _mask(cls, value: str | None) -> str | None:
        return mask_email(value) if value else None


class CartItemResponse(BaseModel):
    id: UUID
    variant_id: UUID
    quantity: int
    created_at: datetime
    # Judged by the same rule add-to-cart and checkout use, in the cart's currency.
    sku: str | None = None
    title: str | None = None
    unit_minor: int | None = None
    line_total_minor: int | None = None
    available: bool = True
    unavailable_reason: str | None = None

    model_config = ConfigDict(from_attributes=True)


class CartChange(BaseModel):
    """Something about a line that differs from what the customer last saw. `was_minor` and
    `now_minor` are unit prices in the cart's currency (None when there is no price to show)."""

    item_id: UUID
    variant_id: UUID
    kind: Literal["price_up", "price_down", "unavailable", "back_available"]
    was_minor: int | None = None
    now_minor: int | None = None


class CartResponse(BaseModel):
    id: UUID
    customer_id: UUID
    status: str
    currency: str = "USD"
    items: list[CartItemResponse] = Field(default_factory=list)
    has_unavailable: bool = False
    subtotal_minor: int = 0
    # The promotion on the cart, and what it takes off (`subtotal_minor` is before it).
    promotion: AppliedPromotion | None = None
    discount_minor: int = 0
    # What moved since the customer last saw the cart; empty once they acknowledge it.
    changes: list[CartChange] = Field(default_factory=list)
    gift: Gift = Field(default_factory=Gift)
    # Shown in the cart when it is a gift: the message is one per order, so the whole cart is
    # the gift.
    gift_notice: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CartSkippedLine(BaseModel):
    variant_id: UUID
    reason: str


class CartMergeResponse(BaseModel):
    cart: CartResponse
    skipped: list[CartSkippedLine] = Field(default_factory=list)


class CartPreviewLine(BaseModel):
    variant_id: UUID
    quantity: int
    sku: str | None = None
    title: str | None = None
    unit_minor: int | None = None
    line_total_minor: int | None = None
    available: bool
    unavailable_reason: str | None = None


class CartPreviewResponse(BaseModel):
    currency: str
    items: list[CartPreviewLine]
    has_unavailable: bool
    subtotal_minor: int


class CheckoutRequest(BaseModel):
    """Where the order ships: a saved address, or one given inline (optionally saved).
    Currency defaults to the customer's preference. `expected_total_minor` is the total the
    customer confirmed: a guard, never an input; a different computed total is refused, so an
    order is never created at a price the customer did not agree to."""

    cart_id: UUID
    address_id: UUID | None = None
    shipping_address: AddressCreate | None = None
    save_address: bool = False
    currency: str | None = Field(None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")
    expected_total_minor: int = Field(..., ge=0)

    @model_validator(mode="after")
    def _one_destination(self) -> Self:
        if (self.address_id is None) == (self.shipping_address is None):
            raise ValueError("provide exactly one of address_id or shipping_address")
        if self.save_address and self.shipping_address is None:
            raise ValueError("save_address applies to a new address only")
        return self

    @field_validator("currency")
    @classmethod
    def _upper(cls, value: str | None) -> str | None:
        return value.upper() if value else value


class QuoteDestination(BaseModel):
    """Just enough to price shipping and tax before an address exists."""

    country: str = Field(..., min_length=2, max_length=3)
    province: str | None = Field(None, max_length=120)
    postal_code: str = Field("", max_length=20)

    @field_validator("country", mode="before")
    @classmethod
    def _country(cls, value: object) -> str:
        try:
            return geo.normalize_country(str(value))
        except ValueError:
            raise field_error("unsupported_country") from None


class QuoteRequest(BaseModel):
    cart_id: UUID
    address_id: UUID | None = None
    destination: QuoteDestination | None = None
    currency: str | None = Field(None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")

    @model_validator(mode="after")
    def _one_destination(self) -> Self:
        if (self.address_id is None) == (self.destination is None):
            raise ValueError("provide exactly one of address_id or destination")
        return self

    @field_validator("currency")
    @classmethod
    def _upper(cls, value: str | None) -> str | None:
        return value.upper() if value else value


class QuoteLineResponse(BaseModel):
    variant_id: UUID
    sku: str
    title: str
    quantity: int
    unit_minor: int
    line_total_minor: int
    discount_minor: int = 0


class UnavailableLine(BaseModel):
    variant_id: UUID
    reason: str


class QuoteResponse(BaseModel):
    """The price before an order exists. Nothing internal: no provider, routing rationale,
    or how shipping was priced."""

    currency: str
    lines: list[QuoteLineResponse]
    subtotal_minor: int
    promotion: AppliedPromotion | None = None
    discount_minor: int = 0
    shipping_minor: int
    shipping_label: str
    tax_minor: int
    total_minor: int
    production_days: int | None = None
    hold_minutes: int
    fx: dict | None = None
    unavailable: list[UnavailableLine] = Field(default_factory=list)


class FulfillmentSummary(BaseModel):
    status: str
    carrier: str | None = None
    tracking_number: str | None = None
    tracking_url: str | None = None


class OrderItemResponse(BaseModel):
    id: UUID
    variant_id: UUID | None
    sku: str
    title: str
    quantity: int
    unit_minor: int
    discount_minor: int = 0

    model_config = ConfigDict(from_attributes=True)


class OrderEventResponse(BaseModel):
    id: UUID
    kind: str
    amount_minor: int | None
    actor: str
    meta: dict
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BulkSavings(BaseModel):
    """What the customer saves on an admin-created bulk order: the items at regular prices
    against what they were charged. Never the provider's discount, cost or floor."""

    regular_subtotal_minor: int
    you_save_minor: int


class OrderResponse(BaseModel):
    id: UUID
    order_number: str
    customer_id: UUID
    status: str
    kind: str = "standard"
    bulk: BulkSavings | None = None
    total_minor: int
    currency: str
    provider: str | None = None
    shipping_address: dict
    price_breakdown: dict
    fulfillment_release_at: datetime | None = None
    gift: OrderGift = Field(default_factory=OrderGift)
    fulfillment: FulfillmentSummary | None = None
    items: list[OrderItemResponse] = Field(default_factory=list)
    events: list[OrderEventResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_validator("shipping_address")
    @classmethod
    def _no_phone_by_default(cls, value: dict) -> dict:
        """The snapshot's phone is stored encrypted. No serialization reveals it unless the
        caller deliberately re-adds it (customer_view, for the order's own customer)."""
        return {k: v for k, v in value.items() if k not in ("phone", "phone_enc")}


# -- customer projection of the event ledger -------------------------------------------
# The ledger is append-only and attributable, so it records admin identities, written
# decision reasons and provider detail. Customers get a projection built from an
# ALLOWLIST: an event type nobody has approved for customers stays hidden, so a new
# internal note can never leak by default. Admin routes keep the full ledger.
_CUSTOMER_ADJUSTMENTS: dict[str, tuple[str, ...]] = {
    "production_hold_until": ("production_hold_until",),
    "refund_pending_provider": ("refund_pending_provider",),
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


_INTERNAL_BREAKDOWN_KEYS = ("provider", "provider_rationale", "shipping_quote")


def customer_view(order: object, fulfillment: FulfillmentSummary | None = None) -> OrderResponse:
    """The order as its customer may see it: events projected (see above), routing and
    shipping-pricing internals removed, and their own phone number decrypted back in."""
    from core.crypto import decrypt_field

    full = OrderResponse.model_validate(order)
    shown = [e for e in map(_customer_event, full.events) if e is not None]
    breakdown = {k: v for k, v in full.price_breakdown.items() if k not in _INTERNAL_BREAKDOWN_KEYS}
    address = dict(full.shipping_address)
    snapshot = getattr(order, "shipping_address", None) or {}
    if snapshot.get("phone_enc"):
        address["phone"] = decrypt_field(snapshot["phone_enc"], "order.shipping_phone")
    regular = getattr(order, "bulk_regular_subtotal_minor", None)
    subtotal = full.price_breakdown.get("subtotal_minor")
    bulk = (
        BulkSavings(regular_subtotal_minor=regular, you_save_minor=regular - subtotal)
        if full.kind == "bulk"
        and isinstance(regular, int)
        and isinstance(subtotal, int)
        and regular > subtotal
        else None
    )
    return full.model_copy(
        update={
            "bulk": bulk,
            "events": shown,
            "provider": None,
            "price_breakdown": breakdown,
            "shipping_address": address,
            "fulfillment": fulfillment,
        }
    )
