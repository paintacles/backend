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

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    customer_access_minutes,
    email_verify_hours,
    frontend_base_url,
    password_reset_minutes,
    refresh_token_days,
)
from core.security import Role, ahash_password, averify_password, issue_token
from domains.customers import repository
from domains.customers.errors import (
    AccountLockedError,
    EmailTakenError,
    EmailUnchangedError,
    InvalidCredentialsError,
    InvalidEmailedTokenError,
    InvalidRefreshTokenError,
    ResendTooSoonError,
)
from domains.customers.models import AuthToken, Customer
from workers import dispatch

VERIFY_EMAIL = "verify_email"
RESET_PASSWORD = "reset_password"
CHANGE_EMAIL = "change_email"

MAX_FAILED_ATTEMPTS = 5  # wrong passwords within FAILURE_WINDOW lock the account for LOCK_FOR
FAILURE_WINDOW = timedelta(minutes=15)
LOCK_FOR = timedelta(minutes=15)

REFRESH_GRACE = timedelta(seconds=30)  # two tabs refreshing together are not a theft
RESEND_COOLDOWN = timedelta(seconds=60)


@dataclass(frozen=True)
class ClientInfo:
    """Where a sign-in came from: a device label (never the raw User-Agent) and an address."""

    device: str | None = None
    ip: str | None = None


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


# -- passwords ------------------------------------------------------------------------------

_dummy_hash: str | None = None


async def burn_password_check(password: str) -> None:
    """Spend the time of a real password check, so an unknown email cannot be told apart from
    a wrong password by how long the answer takes."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = await ahash_password("not-a-real-password")
    await averify_password(_dummy_hash, password)


async def check_password(db: AsyncSession, customer: Customer, password: str) -> None:
    """The one place a password is checked (sign-in and every re-confirmation). Five wrong
    answers inside 15 minutes lock the account for 15 minutes and email its owner; while it is
    locked even the right password is refused. A reset clears the lock.

    Raises AccountLockedError or InvalidCredentialsError. The counters are committed first,
    since the caller's transaction rolls back on the error."""
    now = datetime.now(UTC)
    if customer.locked_until is not None and _aware(customer.locked_until) > now:
        left = int((_aware(customer.locked_until) - now).total_seconds())
        raise AccountLockedError(max(left, 1))
    if await averify_password(customer.password_hash, password):
        if customer.failed_login_count or customer.failed_login_at or customer.locked_until:
            customer.failed_login_count = 0
            customer.failed_login_at = None
            customer.locked_until = None
            await repository.save(db, customer)
        return
    recent = (
        customer.failed_login_at is not None
        and now - _aware(customer.failed_login_at) < FAILURE_WINDOW
    )
    count = (customer.failed_login_count if recent else 0) + 1
    customer.failed_login_at = now
    if count >= MAX_FAILED_ATTEMPTS:
        customer.locked_until = now + LOCK_FOR
        count = 0
        await dispatch.enqueue_account_email(
            db,
            kind="locked",
            dedupe=f"locked:{customer.id}:{secrets.token_hex(6)}",
            to_email=customer.email,
            to_name=_display_name(customer),
            minutes=int(LOCK_FOR.total_seconds() // 60),
        )
    customer.failed_login_count = count
    await repository.save(db, customer)
    await db.commit()
    raise InvalidCredentialsError()


# -- sessions ------------------------------------------------------------------------------


async def start_session(
    db: AsyncSession, customer_id: UUID, client: ClientInfo | None = None
) -> Tokens:
    now = datetime.now(UTC)
    client = client or ClientInfo()
    await repository.purge_dead_sessions(db, customer_id, now)
    refresh = _new_secret()
    row = await repository.create_session(
        db,
        customer_id,
        _digest(refresh),
        now,
        now + timedelta(days=refresh_token_days()),
        device=client.device,
        ip_address=client.ip,
    )
    access, expires_in = _access(customer_id, row.id)
    return Tokens(access, refresh, expires_in)


async def refresh_session(
    db: AsyncSession, refresh_token: str, client: ClientInfo | None = None
) -> Tokens:
    now = datetime.now(UTC)
    old = _digest(refresh_token)
    fresh = _new_secret()
    won = await repository.rotate_refresh(
        db,
        old,
        _digest(fresh),
        now,
        now + timedelta(days=refresh_token_days()),
        ip_address=client.ip if client else None,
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


async def list_sessions(db: AsyncSession, customer_id: UUID) -> list:
    return await repository.list_live_sessions(db, customer_id, datetime.now(UTC))


async def revoke_device(db: AsyncSession, customer_id: UUID, session_id: UUID) -> bool:
    """End one signed-in device. False when it is not one of this customer's live sessions."""
    now = datetime.now(UTC)
    if not await repository.session_is_live(db, session_id, customer_id, now):
        return False
    await repository.revoke_sessions(db, customer_id, now, "device_revoked", only=session_id)
    return True


async def end_all_sessions(db: AsyncSession, customer_id: UUID) -> None:
    await repository.revoke_sessions(db, customer_id, datetime.now(UTC), "logout_all")


async def end_other_sessions(
    db: AsyncSession, customer_id: UUID, keep: UUID | None, reason: str
) -> None:
    await repository.revoke_sessions(db, customer_id, datetime.now(UTC), reason, keep=keep)


# -- emailed tokens ------------------------------------------------------------------------


async def _issue(
    db: AsyncSession,
    customer: Customer,
    purpose: str,
    ttl: timedelta,
    now: datetime,
    email: str | None = None,
) -> tuple[AuthToken, str]:
    """A fresh token, bound to the address it is for (default: the current one); any earlier
    unused one of the same kind stops working."""
    await repository.void_tokens(db, customer.id, purpose, now)
    raw = _new_secret()
    row = await repository.create_token(
        db, customer.id, purpose, _digest(raw), email or customer.email, now, now + ttl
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
    customer.failed_login_count = 0
    customer.failed_login_at = None
    customer.locked_until = None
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


# -- changing the email -----------------------------------------------------------------------


async def request_email_change(
    db: AsyncSession, customer: Customer, new_email: str, password: str
) -> None:
    """The address changes only after the new one is confirmed. Needs the current password, so a
    stolen session cannot redirect the account's mail; the old address is told of the request."""
    await check_password(db, customer, password)
    if new_email == customer.email:
        raise EmailUnchangedError()
    if await repository.email_taken(db, new_email, except_id=customer.id):
        raise EmailTakenError(new_email)
    now = datetime.now(UTC)
    if await repository.token_issued_since(db, customer.id, CHANGE_EMAIL, now - RESEND_COOLDOWN):
        raise ResendTooSoonError(int(RESEND_COOLDOWN.total_seconds()))
    hours = email_verify_hours()
    row, raw = await _issue(db, customer, CHANGE_EMAIL, timedelta(hours=hours), now, new_email)
    await dispatch.enqueue_account_email(
        db,
        kind="confirm_email_change",
        dedupe=f"changeemail:{row.id}",
        to_email=new_email,
        to_name=_display_name(customer),
        link=f"{frontend_base_url()}/confirm-email-change?token={raw}",
        valid_hours=hours,
    )
    await dispatch.enqueue_account_email(
        db,
        kind="email_change_requested",
        dedupe=f"changeemail-notice:{row.id}",
        to_email=customer.email,
        to_name=_display_name(customer),
        new_email=new_email,
    )


async def confirm_email_change(db: AsyncSession, raw_token: str) -> Customer:
    now = datetime.now(UTC)
    row = await repository.consume_token(db, _digest(raw_token), CHANGE_EMAIL, now)
    if row is None:
        raise InvalidEmailedTokenError()
    customer = await repository.get_customer(db, row.customer_id)
    if customer is None or customer.deleted_at is not None:
        raise InvalidEmailedTokenError()
    if await repository.email_taken(db, row.email, except_id=customer.id):
        raise EmailTakenError(row.email)
    old_email = customer.email
    customer.email = row.email
    customer.email_verified_at = now  # the link reached the new mailbox
    try:
        await repository.save(db, customer)
    except IntegrityError as exc:
        await db.rollback()
        raise EmailTakenError(row.email) from exc
    await send_email_changed_notice(db, customer, old_email)
    return customer
