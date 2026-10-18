"""What recommendations keep: small counters that fade with time, never copies of orders.

Everything here is derived from orders and from product content, so it can be rebuilt, and
nothing in it names a customer. See recommendation_math for how the numbers age.

- ProductStats: one row per product that has sold or been viewed. Three counters that halve
  over different periods (orders, trend, views), all as of one day, plus the units sold and
  refunded behind the product's refund rate and whether that rate holds it back.
- ProductPair: how often two products were bought in the same order. Stored once per pair
  (product_a < product_b), so reads look in both columns.
- ProductView: today's anonymous view counts, folded into ProductStats and deleted by the
  next refresh. A day's rows never outlive the refresh that follows them.
- ProductSimilar: the products most like this one by title and tags, with the fingerprint of
  the content it was computed from, so it is recomputed only when that content changes.
- RecommendationState: the one-row bookmark of the refresh job (which orders have been
  counted) and the current trending list.
- RecommendationOverride: an admin's pin or exclusion of one product on another's page.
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
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy import false as sa_false
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin


class ProductStats(Base):
    __tablename__ = "product_stats"
    __table_args__ = (Index("ix_product_stats_as_of", "as_of"),)

    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    # Decayed counters, each valid as of `as_of` (see recommendation_math).
    orders_w: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    trend_w: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    views_w: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    orders_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Refund tracking, faded like orders_w and as of the same day: units sold, and refunded
    # unit-equivalents (a refund of 40% of an order counts 0.4 of each unit in it, scaled by
    # the reason). Their ratio is the product's refund rate.
    units_w: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    refund_w: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    # Set by the refresh: this product's refund rate is high enough to keep it out of
    # recommendations (it stays on sale, and an admin pin still shows it).
    held_back: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_false()
    )
    as_of: Mapped[date] = mapped_column(Date, nullable=False)


class ProductPair(Base):
    __tablename__ = "product_pairs"
    __table_args__ = (
        CheckConstraint("product_a < product_b", name="ck_product_pairs_ordered"),
        Index("ix_product_pairs_product_b", "product_b"),
        Index("ix_product_pairs_as_of", "as_of"),
    )

    product_a: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    product_b: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    together: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )  # lifetime, only grows
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)  # decayed
    as_of: Mapped[date] = mapped_column(Date, nullable=False)


class ProductView(Base):
    __tablename__ = "product_views"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    views: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ProductSimilar(Base):
    __tablename__ = "product_similar"

    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    content_hash: Mapped[str] = mapped_column(String(32), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # [[product_id, score], ...] best first. Ids are not foreign keys on purpose: a product
    # that has since been deleted or hidden is dropped when the list is read.
    related: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)


class RecommendationState(Base):
    __tablename__ = "recommendation_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_recommendation_state_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    # Every settled paid order up to this (time, id) has been counted, exactly once.
    cursor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cursor_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    trending: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    trending_built_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    trending_dirty: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pruned_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Every approved refund up to this (time, id) has been counted, exactly once.
    refund_cursor_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    refund_cursor_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    # The catalog's average refund rate, the yardstick for "unusually high".
    refund_prior: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    refund_swept_on: Mapped[date | None] = mapped_column(Date, nullable=True)


class OverrideAction(str, enum.Enum):
    PIN = "pin"
    EXCLUDE = "exclude"


class RecommendationOverride(IdMixin, Base):
    __tablename__ = "recommendation_overrides"
    __table_args__ = (
        UniqueConstraint("product_id", "related_id", name="uq_recommendation_override_pair"),
        CheckConstraint("product_id <> related_id", name="ck_recommendation_override_distinct"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    related_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    action: Mapped[OverrideAction] = mapped_column(
        Enum(OverrideAction, name="recommendation_override_action"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # pins only
