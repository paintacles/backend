"""Admin accounts. Admins exist only by invitation (or the bootstrap script), sign in with a
password, plus an authenticator code once they have switched the authenticator on from their
profile, hold short-lived sessions like customers do, and every administrative action leaves a
row in the append-only audit log.

Roles: `owner` (everything, plus managing the team) and `admin` (everything else).
Statuses: `active`, `disabled`.

The authenticator is on only when `totp_confirmed_at` is set: a code from the secret has been
proven. A secret without it is an enrolment in progress and is never asked for at sign-in, so
an unfinished setup cannot lock anyone out.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin
from core.encrypted import EncryptedText

OWNER = "owner"
ADMIN = "admin"
ROLES = (OWNER, ADMIN)

ACTIVE = "active"
DISABLED = "disabled"

INVITE = "invite"
PASSWORD_RESET = "password_reset"


class Admin(IdMixin, TimestampMixin, Base):
    __tablename__ = "admins"

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default=ADMIN)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ACTIVE)
    totp_secret: Mapped[str | None] = mapped_column(EncryptedText("admin.totp"), nullable=True)
    # When a code from `totp_secret` was first proven: the authenticator is on. Null with a
    # secret means an enrolment not yet confirmed.
    totp_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The last accepted 30-second step: a code can be used once.
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    failed_login_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    failed_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invited_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    # Fingerprints (device plus network) of past sign-ins; a new one triggers an alert email.
    known_devices: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )

    @property
    def mfa_enabled(self) -> bool:
        """True if the admin has confirmed multi-factor authentication setup.

        :return: Boolean indicating whether MFA is active.
        """
        return self.totp_confirmed_at is not None


class AdminBackupCode(IdMixin, TimestampMixin, Base):
    """A single-use recovery code for an admin who lost their authenticator. Stored as a hash."""

    __tablename__ = "admin_backup_codes"

    admin_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admins.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AdminToken(IdMixin, TimestampMixin, Base):
    """A single-use emailed link: an invitation or a password reset. Stored as a hash. An invitation has no admin yet (`admin_id` is null) and carries
    the role it grants."""

    __tablename__ = "admin_tokens"

    purpose: Mapped[str] = mapped_column(String(20), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admins.id", ondelete="CASCADE"), nullable=True, index=True
    )
    role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    invited_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admins.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AdminSession(IdMixin, TimestampMixin, Base):
    """One admin sign-in; refresh tokens rotate and are stored hashed (see the customers'
    AuthSession, which works the same way)."""

    __tablename__ = "admin_sessions"

    admin_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admins.id", ondelete="CASCADE"), nullable=False, index=True
    )
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    prev_refresh_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    device: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AdminAuditLog(IdMixin, Base):
    """Append-only: who did what to what, and why. No update or delete path exists."""

    __tablename__ = "admin_audit_log"

    admin_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admins.id", ondelete="SET NULL"), nullable=True, index=True
    )
    admin_email: Mapped[str] = mapped_column(String(320), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
