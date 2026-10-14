"""Payment persistence: intents, transactions, reason-coded refunds.

The PSP sits behind the PaymentProvider protocol (providers.py); this domain
only records money movement. TestProvider settles instantly for dev.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.base import Base, IdMixin, TimestampMixin


class PaymentStatus(str, enum.Enum):
    PENDING = "pending"
    REQUIRES_ACTION = "requires_action"  # 3DS / PIN / OTP / AVS outstanding
    CONFIRMED = "confirmed"
    FAILED = "failed"
    REFUNDED = "refunded"
    PARTIALLY_REFUNDED = "partially_refunded"


class RefundReason(str, enum.Enum):
    DEFECT = "defect"
    LOST = "lost"
    PREFERENCE = "preference"
    CANCEL_PRE_PRODUCTION = "cancel_pre_production"


class Payment(IdMixin, TimestampMixin, Base):
    __tablename__ = "payments"

    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, name="payment_status"), nullable=False, default=PaymentStatus.PENDING
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="test")
    provider_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Pending authorization step from the PSP (e.g. {"type": "redirect_url", ...}).
    # Never contains card data; cleared when the payment leaves REQUIRES_ACTION.
    next_action: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Short machine code for the latest failed attempt (e.g. "declined",
    # "card_expired"). Provider free text is never stored here.
    failure_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Charge attempt counter. Each attempt gets its own provider reference
    # ("{payment.id}-{attempt}") so a retry after a decline is a new charge.
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    transactions: Mapped[list[PaymentTransaction]] = relationship(
        back_populates="payment",
        cascade="all, delete-orphan",
        order_by="PaymentTransaction.created_at",
    )


class PaymentTransaction(IdMixin, Base):
    """Money ledger: every charge/refund attempt lands here and is never deleted.

    Rows are created `initiated` (durable intent, committed BEFORE the provider
    is called) and then move only forward to a terminal status:
    charge: initiated -> (pending | requires_action) -> succeeded | failed | mismatch
    refund: initiated -> pending -> succeeded | failed
    """

    __tablename__ = "payment_transactions"
    __table_args__ = (
        UniqueConstraint("reference", name="uq_payment_tx_reference"),
        Index("ix_payment_tx_provider_ref", "provider_ref"),
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Our idempotency anchor for a charge attempt; also the webhook join key.
    # Null for rows that have none (refunds key off provider_ref).
    reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Processor fee in minor units, recorded when a charge is confirmed.
    fee_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    payment: Mapped[Payment] = relationship(back_populates="transactions")


class RefundRequestStatus(str, enum.Enum):
    REQUESTED = "requested"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class RefundRequest(IdMixin, TimestampMixin, Base):
    """A customer's (or an admin's) request to return money. Asking moves nothing:
    only an admin decision creates a refund transaction and calls the provider.
    Every decision records who, why and when."""

    __tablename__ = "refund_requests"
    __table_args__ = (CheckConstraint("amount_minor > 0", name="amount_positive"),)

    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[RefundRequestStatus] = mapped_column(
        Enum(RefundRequestStatus, name="refund_request_status"),
        nullable=False,
        default=RefundRequestStatus.REQUESTED,
        index=True,
    )
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    decided_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The refund ledger row created when (and only when) the request was approved.
    payment_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("payment_transactions.id", ondelete="RESTRICT"), nullable=True, unique=True
    )
