"""Reviews: what customers say about what they bought, and the history of what we did with it.

Every review is kept with its status; only `approved` ones are ever shown. Status changes go
through `service.change_status` alone, which writes the append-only `ReviewEvent` and keeps the
product's rating counters in step. A `ReviewRequest` is the permission to review: one per
delivered order item, carrying the window in which the review may be written.
"""

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin


class ReviewStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    HIDDEN = "hidden"


class ReviewSource(str, enum.Enum):
    CUSTOMER = "customer"
    ADMIN_ENTERED = "admin_entered"  # the customer replied by email and an admin recorded it


class Review(IdMixin, TimestampMixin, Base):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("customer_id", "product_id", name="uq_review_customer_product"),
        CheckConstraint("rating BETWEEN 1 AND 5", name="review_rating_range"),
        CheckConstraint("length(body) BETWEEN 10 AND 2000", name="review_body_length"),
        CheckConstraint("edit_count BETWEEN 0 AND 1", name="review_edit_once"),
        # The public list reads only approved rows, newest first.
        Index(
            "ix_reviews_product_approved",
            "product_id",
            "submitted_at",
            postgresql_where=text("status = 'APPROVED'"),
            sqlite_where=text("status = 'APPROVED'"),
        ),
        Index("ix_reviews_status_submitted", "status", "submitted_at"),
    )

    # The customer row is anonymised, never deleted, so RESTRICT only guards against a manual delete.
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    order_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("order_items.id", ondelete="SET NULL"), nullable=True
    )
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[ReviewStatus] = mapped_column(
        Enum(ReviewStatus, name="review_status"), nullable=False, default=ReviewStatus.PENDING
    )
    source: Mapped[ReviewSource] = mapped_column(
        Enum(ReviewSource, name="review_source"), nullable=False, default=ReviewSource.CUSTOMER
    )
    # True when the order held more than one product: each is reviewed on its own, the flag only
    # records that they came from one checkout.
    bulk_checkout: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # The name shown: first name and last initial, fixed at write time. After account deletion it
    # reads "Verified buyer" and `anonymized_at` says when.
    author_name: Mapped[str] = mapped_column(String(80), nullable=False)
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Why the automatic checks want a person to look (links, blocked words). They never decide.
    flag_reasons: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    edit_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    edit_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    moderated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    moderated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # The shop's public answer, shown under the review.
    store_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    store_reply_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    store_reply_by: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ReviewEvent(IdMixin, Base):
    """Append-only: one row per status change or admin action, never updated or deleted by the
    application. Statuses are stored as their values so the history survives a renamed enum."""

    __tablename__ = "review_events"

    review_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)  # status, reply, edit, created
    from_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Stamped by the application, not `now()`: inside one transaction `now()` is the same instant
    # for every row, which would scramble the order of an edit and the status change it causes.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
    )


class ReviewRequest(IdMixin, Base):
    """Permission to review one delivered order item: opened on delivery, closed by `expires_at`
    (60 days later by default). Whether it is still open is judged against the clock on every
    use; nothing flips a status when it lapses."""

    __tablename__ = "review_requests"
    __table_args__ = (
        Index(
            "ix_review_requests_to_send",
            "opens_at",
            postgresql_where=text("request_handled_at IS NULL"),
            sqlite_where=text("request_handled_at IS NULL"),
        ),
        Index("ix_review_requests_customer_product", "customer_id", "product_id"),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("order_items.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    opens_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Set when the request email has been decided (sent, or skipped because the customer opted
    # out), so a sweep never decides twice. Same for the reminder.
    request_handled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reminder_handled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
