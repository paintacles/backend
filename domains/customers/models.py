"""Customer persistence: accounts plus saved addresses.

Ownership is structural: every address query is scoped to (id, customer_id),
so one customer can never observe another's rows — unknown ids read as 404.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.base import Base, IdMixin, TimestampMixin
from core.encrypted import EncryptedText


class Customer(IdMixin, TimestampMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint("birthday_month BETWEEN 1 AND 12", name="birthday_month_valid"),
    )

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    first_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # E.164, encrypted at rest. Required at registration.
    phone: Mapped[str] = mapped_column(EncryptedText("customer.phone"), nullable=False)
    preferred_currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="USD", server_default="USD"
    )
    # Set when the customer proves they own the address (verification link or password reset
    # link); cleared whenever the email changes. Checkout requires it.
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Promotional email is opt-in and off by default; order and account messages are not
    # promotional and are always sent. The time records when consent was given.
    marketing_emails: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    marketing_consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Password-guessing defence: see account_service.check_password.
    failed_login_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    failed_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set when the customer deleted the account: the row stays (orders and invoices must keep
    # their owner) but holds no personal data. See data_service.delete_account.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The month only (never a day or a year), used for nothing but a reward in that month. It
    # may be changed once a year: `birthday_set_at` is when it was last set, so setting it
    # again to catch this month's reward is refused. Clearing it is always allowed.
    birthday_month: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    birthday_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    addresses: Mapped[list[Address]] = relationship(
        back_populates="customer", cascade="all, delete-orphan", order_by="Address.created_at"
    )

    @property
    def email_verified(self) -> bool:
        return self.email_verified_at is not None


class Address(IdMixin, TimestampMixin, Base):
    __tablename__ = "addresses"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    first_name: Mapped[str] = mapped_column(String(120), nullable=False)
    last_name: Mapped[str] = mapped_column(String(120), nullable=False)
    line1: Mapped[str] = mapped_column(String(255), nullable=False)
    line2: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str] = mapped_column(String(120), nullable=False)
    province: Mapped[str | None] = mapped_column(String(120), nullable=True)
    postal_code: Mapped[str] = mapped_column(String(20), nullable=False)
    country: Mapped[str] = mapped_column(String(2), nullable=False)
    phone: Mapped[str | None] = mapped_column(EncryptedText("address.phone"), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    customer: Mapped[Customer] = relationship(back_populates="addresses")


Index("uq_customers_email_lower", func.lower(Customer.email), unique=True)


class CustomerAccessLog(IdMixin, Base):
    """Append-only: which admin read which customer's decrypted personal data, and when.

    No update or delete path exists. The customer FK is SET NULL so the trail outlives
    an anonymised account.
    """

    __tablename__ = "customer_access_log"

    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("customers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    admin_actor: Mapped[str] = mapped_column(String(255), nullable=False)
    field: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AuthSession(IdMixin, TimestampMixin, Base):
    """One sign-in. The refresh token is stored only as a hash and rotates on every use; the
    previous hash is kept so a replayed (stolen) token is recognised and kills the session.
    Access tokens carry the session id, so revoking the row ends them at once."""

    __tablename__ = "auth_sessions"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    prev_refresh_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # What the customer sees in their device list. Only a label like "Chrome on Windows" is
    # kept (never the raw User-Agent); the address is where the session last refreshed from.
    device: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuthToken(IdMixin, TimestampMixin, Base):
    """A single-use emailed token (verify_email, reset_password), stored as a hash. It is bound
    to the address it was sent to, so a link for an old address stops working after a change."""

    __tablename__ = "auth_tokens"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    purpose: Mapped[str] = mapped_column(String(20), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentToken(IdMixin, TimestampMixin, Base):
    """Personal Access Token for AI shopping agents.

    The raw token is displayed once at creation and never stored. Only the SHA-256
    hash is persisted. Revocation sets `revoked_at`.
    """

    __tablename__ = "agent_tokens"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    scopes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    max_spend_per_order_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_lifetime_spend_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spent_so_far_minor: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    customer: Mapped[Customer] = relationship()


class AgentAuditLog(IdMixin, Base):
    """Immutable audit trail of agent tool executions."""

    __tablename__ = "agent_audit_logs"

    token_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_tokens.id", ondelete="SET NULL"), nullable=True, index=True
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("customers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    arguments: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
