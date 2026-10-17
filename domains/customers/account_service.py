"""Account security: sessions (access + rotating refresh tokens), email confirmation and
password reset.

Sessions. A sign-in creates an `AuthSession`. The access token is short-lived and names its
session, so ending the session (logout, password change, detected theft) ends every access
token it issued at once. The refresh token is opaque, stored only as a hash and rotates on
every use. Presenting a refresh token that was already rotated away means two parties hold
it: the session is revoked. (Two tabs refreshing together are told apart from theft by a
short grace window, in which the loser is simply refused without revoking anything.)

Emailed tokens (confirm email, reset password) are random, single-use, stored as hashes and
bound to the address they were sent to. Asking for a reset never reveals whether the address
has an account.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    customer_access_minutes,
    email_verify_hours,
    frontend_base_url,
    password_reset_minutes,
    refresh_token_days,
)
from core.security import Role, ahash_password, issue_token
from domains.customers import repository
from domains.customers.errors import (
    InvalidEmailedTokenError,
    InvalidRefreshTokenError,
    ResendTooSoonError,
)
from domains.customers.models import AuthToken, Customer
from workers import dispatch

VERIFY_EMAIL = "verify_email"
RESET_PASSWORD = "reset_password"

REFRESH_GRACE = timedelta(seconds=30)  # two tabs refreshing together are not a theft
RESEND_COOLDOWN = timedelta(seconds=60)


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str
    expires_in: int  # seconds the access token lives


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _new_secret() -> str:
    return secrets.token_urlsafe(32)


def _access(customer_id: UUID, session_id: UUID) -> tuple[str, int]:
    lifetime = timedelta(minutes=customer_access_minutes())
    token = issue_token(customer_id, Role.CUSTOMER, expires_in=lifetime, session_id=session_id)
    return token, int(lifetime.total_seconds())


# -- sessions ------------------------------------------------------------------------------


async def start_session(db: AsyncSession, customer_id: UUID) -> Tokens:
    now = datetime.now(UTC)
    await repository.purge_dead_sessions(db, customer_id, now)
    refresh = _new_secret()
    row = await repository.create_session(
        db, customer_id, _digest(refresh), now, now + timedelta(days=refresh_token_days())
    )
    access, expires_in = _access(customer_id, row.id)
    return Tokens(access, refresh, expires_in)


async def refresh_session(db: AsyncSession, refresh_token: str) -> Tokens:
    now = datetime.now(UTC)
    old = _digest(refresh_token)
    fresh = _new_secret()
    won = await repository.rotate_refresh(
        db, old, _digest(fresh), now, now + timedelta(days=refresh_token_days())
    )
    if won is None:
        stale = await repository.get_session_by_prev_hash(db, old)
        if (
            stale is not None
            and stale.revoked_at is None
            and stale.rotated_at is not None
            and now - _aware(stale.rotated_at) > REFRESH_GRACE
        ):
            # An old token came back after its replacement was issued: someone is replaying it.
            await repository.revoke_sessions(
                db, stale.customer_id, now, "refresh_reuse", only=stale.id
            )
            await db.commit()  # the revocation must outlive the 401 below
        raise InvalidRefreshTokenError()
    session_id, customer_id = won
    access, expires_in = _access(customer_id, session_id)
    return Tokens(access, fresh, expires_in)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def end_session(db: AsyncSession, customer_id: UUID, session_id: UUID) -> None:
    await repository.revoke_sessions(db, customer_id, datetime.now(UTC), "logout", only=session_id)


async def end_all_sessions(db: AsyncSession, customer_id: UUID) -> None:
    await repository.revoke_sessions(db, customer_id, datetime.now(UTC), "logout_all")


async def end_other_sessions(
    db: AsyncSession, customer_id: UUID, keep: UUID | None, reason: str
) -> None:
    await repository.revoke_sessions(db, customer_id, datetime.now(UTC), reason, keep=keep)


# -- emailed tokens ------------------------------------------------------------------------


async def _issue(
    db: AsyncSession, customer: Customer, purpose: str, ttl: timedelta, now: datetime
) -> tuple[AuthToken, str]:
    """A fresh token; any earlier unused one of the same kind stops working."""
    await repository.void_tokens(db, customer.id, purpose, now)
    raw = _new_secret()
    row = await repository.create_token(
        db, customer.id, purpose, _digest(raw), customer.email, now, now + ttl
    )
    return row, raw


def _display_name(customer: Customer) -> str:
    return customer.first_name or ""


async def send_email_verification(
    db: AsyncSession, customer: Customer, *, welcome: bool = False
) -> None:
    now = datetime.now(UTC)
    hours = email_verify_hours()
    row, raw = await _issue(db, customer, VERIFY_EMAIL, timedelta(hours=hours), now)
    await dispatch.enqueue_account_email(
        db,
        kind="verify_email",
        dedupe=f"verify:{row.id}",
        to_email=customer.email,
        to_name=_display_name(customer),
        link=f"{frontend_base_url()}/verify-email?token={raw}",
        valid_hours=hours,
        welcome=welcome,
    )


async def resend_email_verification(db: AsyncSession, customer: Customer) -> None:
    """Already confirmed is a quiet success; otherwise at most one message a minute."""
    if customer.email_verified_at is not None:
        return
    since = datetime.now(UTC) - RESEND_COOLDOWN
    if await repository.token_issued_since(db, customer.id, VERIFY_EMAIL, since):
        raise ResendTooSoonError(int(RESEND_COOLDOWN.total_seconds()))
    await send_email_verification(db, customer)


async def verify_email(db: AsyncSession, raw_token: str) -> Customer:
    """Spend a confirmation link. It only counts while the account still has the address the
    link was sent to."""
    now = datetime.now(UTC)
    row = await repository.consume_token(db, _digest(raw_token), VERIFY_EMAIL, now)
    if row is None:
        raise InvalidEmailedTokenError()
    customer = await repository.get_customer(db, row.customer_id)
    if customer is None or customer.email != row.email:
        raise InvalidEmailedTokenError()
    if customer.email_verified_at is None:
        customer.email_verified_at = now
        await repository.save(db, customer)
    return customer


async def forgot_password(db: AsyncSession, email: str) -> None:
    """Send a reset link if the address has an account. The caller answers the same way
    either way; a request within a minute of the last one is dropped quietly."""
    customer = await repository.get_by_email(db, email)
    if customer is None:
        return
    now = datetime.now(UTC)
    if await repository.token_issued_since(db, customer.id, RESET_PASSWORD, now - RESEND_COOLDOWN):
        return
    minutes = password_reset_minutes()
    row, raw = await _issue(db, customer, RESET_PASSWORD, timedelta(minutes=minutes), now)
    await dispatch.enqueue_account_email(
        db,
        kind="password_reset",
        dedupe=f"reset:{row.id}",
        to_email=customer.email,
        to_name=_display_name(customer),
        link=f"{frontend_base_url()}/reset-password?token={raw}",
        valid_minutes=minutes,
    )


async def reset_password(db: AsyncSession, raw_token: str, new_password: str) -> None:
    """Set a new password with a reset link. Every session ends (the customer signs in again);
    reaching the mailbox also proves the address, so it counts as confirmed."""
    now = datetime.now(UTC)
    row = await repository.consume_token(db, _digest(raw_token), RESET_PASSWORD, now)
    if row is None:
        raise InvalidEmailedTokenError()
    customer = await repository.get_customer(db, row.customer_id)
    if customer is None or customer.email != row.email:
        raise InvalidEmailedTokenError()
    customer.password_hash = await ahash_password(new_password)
    if customer.email_verified_at is None:
        customer.email_verified_at = now
    await repository.save(db, customer)
    await repository.revoke_sessions(db, customer.id, now, "password_reset")
    await send_password_changed_notice(db, customer)


async def send_password_changed_notice(db: AsyncSession, customer: Customer) -> None:
    await dispatch.enqueue_account_email(
        db,
        kind="password_changed",
        dedupe=f"pwchanged:{customer.id}:{secrets.token_hex(6)}",
        to_email=customer.email,
        to_name=_display_name(customer),
    )


async def send_email_changed_notice(db: AsyncSession, customer: Customer, old_email: str) -> None:
    """Tell the previous address its account now points elsewhere."""
    await dispatch.enqueue_account_email(
        db,
        kind="email_changed",
        dedupe=f"emailchanged:{customer.id}:{secrets.token_hex(6)}",
        to_email=old_email,
        to_name=_display_name(customer),
        new_email=customer.email,
    )
