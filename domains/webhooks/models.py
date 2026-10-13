"""Webhook persistence: dedupe ledger plus provider claims.

Neither provider signs webhooks with a documented HMAC scheme, so
authenticity comes from fetch-and-confirm (re-read the order from the
provider API and require id agreement) plus an optional operator shared
secret. Replays dedupe on event_id; unknown shapes record without applying.
"""

import enum
import uuid

from sqlalchemy import Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin


class ClaimStatus(str, enum.Enum):
    OPENED = "opened"
    APPROVED = "approved"
    DENIED = "denied"


class ClaimKind(str, enum.Enum):
    DEFECT = "defect"
    LOST = "lost"


class ProcessedEvent(IdMixin, TimestampMixin, Base):
    __tablename__ = "processed_events"
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_provider_event"),)

    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_id: Mapped[str] = mapped_column(String(512), nullable=False)
    applied: Mapped[bool] = mapped_column(nullable=False, default=False)
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)
    raw: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")


class ProviderClaim(IdMixin, TimestampMixin, Base):
    __tablename__ = "provider_claims"

    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    provider_order_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    kind: Mapped[ClaimKind] = mapped_column(Enum(ClaimKind, name="claim_kind"), nullable=False)
    status: Mapped[ClaimStatus] = mapped_column(
        Enum(ClaimStatus, name="claim_status"), nullable=False, default=ClaimStatus.OPENED
    )
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
