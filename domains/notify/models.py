"""Notification log: the send ledger. One row per (channel, dedupe_key);
the unique constraint — not application discipline — is what stops
concurrent double-sends (see service docstring for the crash-window caveat).
"""

import enum

from sqlalchemy import Enum, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin


class NotificationStatus(str, enum.Enum):
    SENT = "sent"
    FAILED = "failed"


class NotificationLog(IdMixin, TimestampMixin, Base):
    __tablename__ = "notification_log"
    __table_args__ = (UniqueConstraint("channel", "dedupe_key", name="uq_notify_dedupe"),)

    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[NotificationStatus] = mapped_column(
        Enum(NotificationStatus, name="notification_status"), nullable=False
    )
    provider_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error: Mapped[str | None] = mapped_column(String(1024), nullable=True)
