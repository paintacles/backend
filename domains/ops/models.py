"""Operational persistence: dead letters and the task outbox.

Dead letters are upserted by (task, key) — retries update the row instead
of duplicating it. The outbox is the serverless runner's queue (task 45):
worker mode ignores it, route mode claims from it.
"""

import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin


class OutboxStatus(str, enum.Enum):
    PENDING = "pending"
    CLAIMED = "claimed"
    DONE = "done"
    FAILED = "failed"


class DeadLetter(IdMixin, TimestampMixin, Base):
    __tablename__ = "dead_letters"
    __table_args__ = (UniqueConstraint("task_name", "dedupe_key", name="uq_dead_letter"),)

    task_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    dedupe_key: Mapped[str] = mapped_column(String(512), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_error: Mapped[str] = mapped_column(String(2048), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")


class TaskOutbox(IdMixin, TimestampMixin, Base):
    __tablename__ = "task_outbox"

    task_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    status: Mapped[OutboxStatus] = mapped_column(
        Enum(OutboxStatus, name="outbox_status"), nullable=False, default=OutboxStatus.PENDING
    )
    claimed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
