"""Order persistence: carts, orders with frozen snapshots, ledger events.

Snapshots, not references: unit prices, address, and the full price
breakdown are frozen at checkout. Later catalog/address edits can never
rewrite what the customer agreed to. Orders are never hard-deleted.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.base import Base, IdMixin, TimestampMixin
from core.encrypted import EncryptedText


class CartStatus(str, enum.Enum):
    ACTIVE = "active"
    CONVERTED = "converted"
    ABANDONED = "abandoned"


class OrderStatus(str, enum.Enum):
    PENDING_PAYMENT = "pending_payment"
    PAID = "paid"
    ROUTED = "routed"
    FULFILLED = "fulfilled"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"


class OrderEventKind(str, enum.Enum):
    CREATED = "created"
    PAID = "paid"
    PAYMENT_FAILED = "payment_failed"
    ROUTED = "routed"
    FULFILLED = "fulfilled"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"
    ADJUSTMENT = "adjustment"


ORDER_KIND_STANDARD = "standard"
ORDER_KIND_BULK = "bulk"

GIFT_MESSAGE_MAX = 200  # the length of the card the gift message is typed onto


class GiftMixin:
    """Gift details, on the cart while the customer edits them and copied onto the order at
    checkout. They never affect the price. The recipient's email is personal data about someone
    who is not our customer: encrypted, and cleared once it has been used or can no longer be
    (see orders.service.forget_recipient_email); the address then lives on, for a limited time
    only, in its GiftRecipientRecord."""

    is_gift: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    gift_message: Mapped[str | None] = mapped_column(String(GIFT_MESSAGE_MAX), nullable=True)
    gift_recipient_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    gift_recipient_email: Mapped[str | None] = mapped_column(
        EncryptedText("order.gift_recipient_email"), nullable=True
    )

    @property
    def gift(self) -> dict:
        return {
            "is_gift": self.is_gift,
            "message": self.gift_message,
            "recipient_name": self.gift_recipient_name,
            "recipient_email": self.gift_recipient_email,
        }


class Cart(GiftMixin, IdMixin, TimestampMixin, Base):
    __tablename__ = "carts"
    # One active cart per customer: creating a cart returns the existing one. Enum labels
    # are the member names (see the orders migration), hence 'ACTIVE'.
    __table_args__ = (
        Index(
            "uq_cart_one_active_per_customer",
            "customer_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
            sqlite_where=text("status = 'ACTIVE'"),
        ),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[CartStatus] = mapped_column(
        Enum(CartStatus, name="cart_status"), nullable=False, default=CartStatus.ACTIVE
    )
    # The promotion the customer applied. Kept even if it later stops working (the cart then
    # shows why); a promotion is never deleted, so the reference cannot dangle.
    promotion_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("promotions.id", ondelete="SET NULL"), nullable=True
    )

    # When the customer was last reminded about this cart. A cart is reminded once each time it
    # goes idle: touching it again starts a new idle period.
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    items: Mapped[list[CartItem]] = relationship(
        back_populates="cart", cascade="all, delete-orphan", order_by="CartItem.created_at"
    )


class CartItem(IdMixin, TimestampMixin, Base):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("cart_id", "variant_id", name="uq_cart_variant"),)

    cart_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("carts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("variants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # What the customer last saw for this line: the unit price (in `seen_currency`) and
    # whether it could be bought. The cart view compares them with the live values to report
    # what changed; only adding the line or acknowledging the cart moves them, so a change
    # stays visible until the customer has seen it. Checkout never uses them: it always
    # charges the live price.
    seen_unit_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seen_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    seen_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    cart: Mapped[Cart] = relationship(back_populates="items")


class Order(GiftMixin, IdMixin, TimestampMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("customer_id", "idempotency_key", name="uq_order_idempotency"),
        CheckConstraint("kind IN ('standard','bulk')", name="kind_valid"),
    )

    order_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[OrderStatus] = mapped_column(
        Enum(OrderStatus, name="order_status"), nullable=False, default=OrderStatus.PENDING_PAYMENT
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    total_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    # The total in USD at the rate the order was priced with, rounded down: what loyalty
    # rewards measure spend in, so an order in another currency counts the same as in USD.
    total_usd_minor: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    shipping_address: Mapped[dict] = mapped_column(JSONB, nullable=False)
    price_breakdown: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # Set once when payment is confirmed. The order may go to print at this time and not
    # before; NULL until paid, and again when an admin must release it by hand.
    fulfillment_release_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    # 'bulk' is 20 or more units in one admin-created order (BULK_MIN_UNITS). A string with a
    # check constraint, not an enum: adding a kind then needs no Postgres enum migration.
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ORDER_KIND_STANDARD, server_default=ORDER_KIND_STANDARD
    )
    # Admin-only pricing record of an order the owner built in the console (cost, floor, print
    # provider, observed charges). Non-null means the order was admin-created, whatever its
    # kind. Never part of a customer schema.
    bulk_meta: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # What the lines would cost at regular catalog prices, in the order currency: the customer
    # is shown the difference as their saving.
    bulk_regular_subtotal_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)

    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderItem.created_at"
    )
    events: Mapped[list[OrderEvent]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderEvent.created_at"
    )


class OrderItem(IdMixin, TimestampMixin, Base):
    __tablename__ = "order_items"

    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("variants.id", ondelete="SET NULL"), nullable=True
    )
    sku: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    # What the provider charged us for this line at sale time (USD), when known: lets margin be
    # reported later without trusting a catalog that may have changed.
    cost_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    # What an applied promotion took off this line (order currency), so a refund or return of
    # one line can be worked out exactly.
    discount_minor: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    order: Mapped[Order] = relationship(back_populates="items")


class OrderEvent(IdMixin, Base):
    """Append-only ledger. No update or delete path exists by design."""

    __tablename__ = "order_events"
    # Lets the recommendation refresh walk newly paid orders in time order without a scan.
    __table_args__ = (Index("ix_order_events_kind_created", "kind", "created_at", "id"),)

    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[OrderEventKind] = mapped_column(
        Enum(OrderEventKind, name="order_event_kind"), nullable=False
    )
    amount_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    order: Mapped[Order] = relationship(back_populates="events")


# Why a gift recipient's address left the order. The last two are the order's own end states.
GIFT_RECORD_REASONS = ("sent", "suppressed", "cancelled", "refunded", "expired")


class GiftRecipientRecord(IdMixin, Base):
    """Audit record of a gift recipient's email address, written once, when the address leaves
    the order: who the recipient was and why the order let go of the address. Not used to write
    to anyone. Kept until `expires_at` (GIFT_AUDIT_DAYS), then deleted by the daily purge."""

    __tablename__ = "gift_recipient_records"
    __table_args__ = (
        CheckConstraint(
            "reason IN ({})".format(", ".join(f"'{r}'" for r in GIFT_RECORD_REASONS)),
            name="reason_known",
        ),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    recipient_email: Mapped[str] = mapped_column(
        EncryptedText("gift_recipient_record.recipient_email"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
