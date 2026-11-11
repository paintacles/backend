"""Persistence models for assisted-sales quotes: personalisation and bulk orders.

Quotes represent inquiries for custom text, colors, and product transfers on exact
variants, as well as volume orders (20+ units) for organizations and events.
Both follow a quote-driven lifecycle (pending -> completed or declined), completely
isolated from the standard retail checkout and automated fulfillment pipeline.

Principles:
- Immutable catalog snapshots (product title, variant title, SKU, price, attributes)
  frozen at creation time to prevent catalog updates from corrupting quote truth.
- Foreign keys set to SET NULL or CASCADE so delisted variants preserve historical quotes.
- Monotonic state machine with attributable admin action timestamps and notes.
"""

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin


class QuoteStatus(str, enum.Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    DECLINED = "declined"


class PersonalisationCategory(str, enum.Enum):
    TEXT_OR_GRAPHIC = "text_or_graphic"
    SPECIFIC_COLOR = "specific_color"
    DIFFERENT_PRODUCT = "different_product"
    OTHER = "other"


class QuoteDeclineReason(str, enum.Enum):
    INFEASIBLE = "infeasible"
    CONTENT_POLICY = "content_policy"
    TIMELINE = "timeline"
    OUT_OF_STOCK = "out_of_stock"
    PRICE_REJECTED = "price_rejected"
    UNRESPONSIVE = "unresponsive"
    OTHER = "other"


class PersonalisationQuote(IdMixin, TimestampMixin, Base):
    __tablename__ = "personalisation_quotes"
    __table_args__ = (
        Index(
            "uq_personalisation_quotes_pending",
            "customer_id",
            "variant_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        Index("ix_personalisation_quotes_status_created_at", "status", "created_at"),
        Index("ix_personalisation_quotes_customer_status", "customer_id", "status"),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("variants.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Immutable snapshot of the variant at submission time
    product_title: Mapped[str] = mapped_column(String(255), nullable=False)
    variant_title: Mapped[str] = mapped_column(String(255), nullable=False)
    sku: Mapped[str] = mapped_column(String(128), nullable=False)
    price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="USD", server_default="USD"
    )
    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")

    # The customer request
    category: Mapped[PersonalisationCategory] = mapped_column(
        Enum(
            PersonalisationCategory,
            name="personalisation_category",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
    )
    note: Mapped[str] = mapped_column(String(300), nullable=False)

    # Resolution state
    status: Mapped[QuoteStatus] = mapped_column(
        Enum(
            QuoteStatus,
            name="quote_status",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=QuoteStatus.PENDING,
        server_default="pending",
        index=True,
    )
    admin_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    decline_reason: Mapped[QuoteDeclineReason | None] = mapped_column(
        Enum(
            QuoteDeclineReason,
            name="quote_decline_reason",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=True,
    )
    customer_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    handled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BulkQuote(IdMixin, TimestampMixin, Base):
    __tablename__ = "bulk_quotes"
    __table_args__ = (
        CheckConstraint("quantity >= 20", name="ck_bulk_quotes_quantity_min_20"),
        CheckConstraint(
            "custom_kind IS NULL OR custom_design", name="ck_bulk_quotes_kind_needs_custom"
        ),
        Index(
            "uq_bulk_quotes_pending",
            "customer_id",
            "product_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        Index("ix_bulk_quotes_status_created_at", "status", "created_at"),
        Index("ix_bulk_quotes_customer_status", "customer_id", "status"),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Immutable snapshot of the product at submission time
    product_title: Mapped[str] = mapped_column(String(255), nullable=False)
    product_slug: Mapped[str] = mapped_column(String(255), nullable=False)
    base_price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="USD", server_default="USD"
    )

    # The customer request
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    target_delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    destination_country: Mapped[str] = mapped_column(String(2), nullable=False)
    breakdown_notes: Mapped[str] = mapped_column(Text, nullable=False)

    # A request for a design that is not in the catalog. It has no product: the snapshot above holds
    # the placeholder title, and `custom_kind` is the category handle the customer leaned towards.
    custom_design: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    custom_kind: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Resolution state
    status: Mapped[QuoteStatus] = mapped_column(
        Enum(
            QuoteStatus,
            name="quote_status",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=QuoteStatus.PENDING,
        server_default="pending",
        index=True,
    )
    admin_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    decline_reason: Mapped[QuoteDeclineReason | None] = mapped_column(
        Enum(
            QuoteDeclineReason,
            name="quote_decline_reason",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=True,
    )
    customer_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    handled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
