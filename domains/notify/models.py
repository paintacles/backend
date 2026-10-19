"""Notification persistence: the send ledger, the suppression list and customer preferences.

Ledger: one row per (channel, dedupe_key); the unique constraint, not application discipline,
is what stops concurrent double-sends (see service docstring for the crash-window caveat).
Suppression: addresses we must not write to again, appended by provider feedback.
Preferences: only the choices that differ from a category's default are stored.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin


class NotificationStatus(str, enum.Enum):
    CLAIMED = "claimed"  # a sender owns the key and has not finished; retry may send
    SENT = "sent"
    FAILED = "failed"  # the send raised; retry may send


class NotificationLog(IdMixin, TimestampMixin, Base):
    __tablename__ = "notification_log"
    __table_args__ = (UniqueConstraint("channel", "dedupe_key", name="uq_notify_dedupe"),)

    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[NotificationStatus] = mapped_column(
        Enum(NotificationStatus, name="notification_status"), nullable=False
    )
    # Brevo's messageId: how a delivery or bounce event finds its row.
    provider_ref: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    error: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # What the provider later told us. SENT only means the provider accepted the message.
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    bounced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_event: Mapped[str | None] = mapped_column(String(32), nullable=True)


class SuppressionReason(str, enum.Enum):
    HARD_BOUNCE = "hard_bounce"
    COMPLAINT = "complaint"
    BLOCKED = "blocked"
    UNSUBSCRIBE = "unsubscribe"  # stops optional mail only; the others stop everything


class EmailSuppression(IdMixin, TimestampMixin, Base):
    """An address we stopped writing to. Rows are only ever added by provider feedback and only
    removed by an operator's explicit decision, so the list never silently shrinks."""

    __tablename__ = "email_suppressions"

    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)  # lower-cased
    reason: Mapped[SuppressionReason] = mapped_column(
        Enum(SuppressionReason, name="suppression_reason"), nullable=False
    )
    source_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)


class CustomerEmailPreference(IdMixin, TimestampMixin, Base):
    """A customer's choice for one optional category, stored only when it differs from the
    category default (absence means the default)."""

    __tablename__ = "customer_email_preferences"
    __table_args__ = (UniqueConstraint("customer_id", "category", name="uq_email_pref_category"),)

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
