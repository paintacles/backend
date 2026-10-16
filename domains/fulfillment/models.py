"""Fulfillment persistence: provider executions + variant mappings.

A Fulfillment is the provider-side twin of an Order. Status mirrors what
the provider last confirmed — never what we hope. Variant mappings are
explicit admin-managed rows; a missing mapping blocks routing loudly.
"""

import enum
import uuid

from sqlalchemy import Enum, ForeignKey, String, UniqueConstraint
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
