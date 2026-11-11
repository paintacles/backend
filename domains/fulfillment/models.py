"""Fulfillment persistence: provider executions + variant mappings.

A Fulfillment is the provider-side twin of an Order. Status mirrors what
the provider last confirmed — never what we hope. Variant mappings are
explicit admin-managed rows; a missing mapping blocks routing loudly.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin


class FulfillmentStatus(str, enum.Enum):
    CREATED = "created"
    ROUTED = "routed"
    FULFILLED = "fulfilled"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class Fulfillment(IdMixin, TimestampMixin, Base):
    __tablename__ = "fulfillments"

    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, unique=True, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_order_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    status: Mapped[FulfillmentStatus] = mapped_column(
        Enum(FulfillmentStatus, name="fulfillment_status"),
        nullable=False,
        default=FulfillmentStatus.CREATED,
    )
    tracking_number: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tracking_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    carrier: Mapped[str | None] = mapped_column(String(120), nullable=True)
    raw: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")


class ProviderVariantMap(IdMixin, TimestampMixin, Base):
    """Our Variant → provider variant id. Admin-managed, never inferred."""

    __tablename__ = "provider_variant_map"
    __table_args__ = (UniqueConstraint("variant_id", "provider", name="uq_variant_provider"),)

    variant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("variants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_variant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    print_files: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    # Adapter-owned ids the provider needs to build a valid order line (Printify:
    # product_id, blueprint_id, print_provider_id, print_positions). Written by the
    # provider sync; frozen onto each order line at checkout like print_files.
    provider_refs: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")


class ProviderShippingProfile(IdMixin, Base):
    """One of a provider's published shipping rates (Printify: flat first-item and
    additional-item cost per country for a set of variants of one blueprint and print
    provider). Synced on a schedule; used as the fallback when the provider cannot be
    asked for a live quote. A sync replaces all rows of one (provider, blueprint,
    print provider) in one transaction.
    """

    __tablename__ = "provider_shipping_profiles"
    __table_args__ = (
        Index("ix_shipping_profiles_pair", "provider", "blueprint_id", "print_provider_id"),
    )

    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    blueprint_id: Mapped[int] = mapped_column(Integer, nullable=False)
    print_provider_id: Mapped[int] = mapped_column(Integer, nullable=False)
    variant_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    countries: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    first_item_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    additional_item_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    handling_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OrderPrintFile(IdMixin, TimestampMixin, Base):
    """What fulfillment will send for an order line, frozen at checkout.

    The provider variant id and mapped print-file URLs are copied from the variant
    mapping when the order is created. The mapping is editable at any time; an
    order already sold must not print differently because an admin edited it later.
    One row per order item, written once, never updated. The one exception is retirement of an
    event product (orders.bulk_retention): its `urls`, which are the customer's design, are
    emptied so the design is not kept.
    """

    __tablename__ = "order_print_files"

    order_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("order_items.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_variant_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    urls: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    provider_refs: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
