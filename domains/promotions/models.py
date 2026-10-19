"""Promotion persistence: the offers an admin defines, the coupons customers hold, and the
ledger of what was redeemed.

Rules this schema enforces, not just the code:
- A promotion always ends, and never runs for 90 days or more (`ends_at` is NOT NULL and the
  window is checked in the database as well as by the API).
- Grants and redemptions are never deleted: their foreign keys RESTRICT, so a coupon a
  customer once held (and an order that used one) stays on record after it expires.
- One redemption per order; one grant per (promotion, customer).
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin

# The hard ceiling on how long any promotion may run. The API enforces a stricter, configured
# limit (PROMOTION_MAX_DAYS); this is the line the database itself refuses to cross.
MAX_WINDOW_DAYS = 90
EGG_DISCOVERY_CEILING = 1000


class PromotionKind(str, enum.Enum):
    PERCENT = "percent"
    FIXED_AMOUNT = "fixed_amount"


class PromotionAudience(str, enum.Enum):
    PUBLIC = "public"  # anyone with the code
    QUALIFIED = "qualified"  # one shared code that only works for customers who qualify
    LOYALTY = "loyalty"  # a personal coupon issued automatically to customers who qualify
    EGG = "egg"  # a personal coupon found by doing something; limited discoveries
    PERSONAL = "personal"  # a personal coupon an admin issued to one customer


class PromotionScope(str, enum.Enum):
    ORDER = "order"
    COLLECTIONS = "collections"
    PRODUCTS = "products"


class PromotionStatus(str, enum.Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    EXPIRED = "expired"
    ARCHIVED = "archived"


class GrantStatus(str, enum.Enum):
    AVAILABLE = "available"
    USED = "used"
    EXPIRED = "expired"
    REVOKED = "revoked"


class RedemptionStatus(str, enum.Enum):
    HELD = "held"  # the order exists and is unpaid
    CONSUMED = "consumed"  # the order was paid
    RELEASED = "released"  # the order was cancelled before it was paid


def _in(column: str, enum_type: type[enum.Enum]) -> str:
    return f"{column} IN ({', '.join(repr(m.value) for m in enum_type)})"


class Promotion(IdMixin, TimestampMixin, Base):
    __tablename__ = "promotions"
    __table_args__ = (
        CheckConstraint(_in("kind", PromotionKind), name="kind_known"),
        CheckConstraint(_in("audience", PromotionAudience), name="audience_known"),
        CheckConstraint(_in("scope", PromotionScope), name="scope_known"),
        CheckConstraint(_in("status", PromotionStatus), name="status_known"),
        CheckConstraint("ends_at > starts_at", name="window_ordered"),
        CheckConstraint(
            "(kind = 'percent' AND percent_bp BETWEEN 1 AND 10000 AND amount_usd_minor IS NULL)"
            " OR (kind = 'fixed_amount' AND amount_usd_minor >= 1 AND percent_bp IS NULL)",
            name="value_matches_kind",
        ),
        CheckConstraint("per_customer_cap >= 1", name="per_customer_cap_positive"),
        CheckConstraint("total_cap IS NULL OR total_cap >= 1", name="total_cap_positive"),
        CheckConstraint(
            f"max_discoveries IS NULL OR max_discoveries BETWEEN 1 AND {EGG_DISCOVERY_CEILING}",
            name="discoveries_bounded",
        ),
        CheckConstraint(
            "audience <> 'egg' OR max_discoveries IS NOT NULL", name="egg_has_discovery_limit"
        ),
        # Postgres only (interval arithmetic): the same rule the API applies, as a backstop.
        CheckConstraint(
            f"ends_at - starts_at < interval '{MAX_WINDOW_DAYS} days'", name="window_bounded"
        ).ddl_if(dialect="postgresql"),
        Index(
            "uq_promotions_code",
            "code",
            unique=True,
            postgresql_where=text("code IS NOT NULL"),
            sqlite_where=text("code IS NOT NULL"),
        ),
        Index("ix_promotions_status_ends", "status", "ends_at"),
    )

    # `name` is the admin's label; `title` and `description` are what the customer reads.
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Stored upper case. Null for a promotion nobody types (loyalty and egg rewards are found,
    # not entered), though a code may still be set so a found reward can be applied by it.
    code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    audience: Mapped[str] = mapped_column(String(16), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    percent_bp: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1500 = 15%
    amount_usd_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_discount_usd_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_subtotal_usd_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="order")
    scope_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_cap: Mapped[int | None] = mapped_column(Integer, nullable=True)
    per_customer_cap: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Admin only, never returned to a customer. What a customer must have done to qualify.
    qualification: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    max_discoveries: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The admin's tick: email the customers it applies to when it goes live (and remind them
    # halfway and 48 hours before the end). The sweep sends the announcement in batches:
    # `announce_cursor` is the last customer reached, `announced_at` is when it finished.
    send_email: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    announce_cursor: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    announced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)


class PromotionGrant(IdMixin, TimestampMixin, Base):
    """A coupon in one customer's wallet. Kept after it expires (archived), never deleted."""

    __tablename__ = "promotion_grants"
    __table_args__ = (
        UniqueConstraint("promotion_id", "customer_id", name="uq_grant_promotion_customer"),
        CheckConstraint(_in("status", GrantStatus), name="status_known"),
        Index("ix_grants_customer_status", "customer_id", "status", "expires_at"),
    )

    promotion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    # claimed (entered a shared code), issued (an admin), reward (loyalty), egg (discovered).
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    # Admin only: why this customer holds it.
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    issued_by: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="available")
    used_order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(255), nullable=True)


class PromotionRedemption(IdMixin, Base):
    """One order's use of one promotion. Counts toward the caps while held or consumed."""

    __tablename__ = "promotion_redemptions"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_redemption_order"),
        CheckConstraint(_in("status", RedemptionStatus), name="status_known"),
        Index("ix_redemptions_promotion_status", "promotion_id", "status"),
        Index("ix_redemptions_customer_promotion", "customer_id", "promotion_id", "status"),
    )

    promotion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotions.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    grant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("promotion_grants.id", ondelete="RESTRICT"), nullable=True
    )
    discount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="held")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PromotionNotice(IdMixin, Base):
    """That a customer was told about a promotion at a given stage. One row per
    (promotion, customer, stage), so a sweep that runs twice never writes twice, and it knows
    whom it has already reached. Written whether or not the customer accepts promotional mail
    (the mail itself is gated); it is a record of the sweep's progress, not of delivery."""

    __tablename__ = "promotion_notices"
    __table_args__ = (
        UniqueConstraint("promotion_id", "customer_id", "stage", name="uq_notice_stage"),
        CheckConstraint("stage IN ('announce', 'issued', 'half', 'expiry')", name="stage_known"),
    )

    promotion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    stage: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
