"""Admin authentication: sign-in with password + authenticator code, rotating refresh
sessions, invitations, authenticator re-enrolment and password recovery.

Sign-in checks the password, then the code; either failing counts toward the same lockout
(core.password_guard), and the counters only reset once BOTH pass, so knowing the password
does not allow unlimited guessing of the six-digit code. A code works once (its 30-second step
is remembered). Unknown email, wrong password, wrong code, disabled account and locked account
all answer the same way.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core import password_guard, totp
from core.config import (
    admin_access_minutes,
    admin_base_url,
    admin_invite_hours,
    admin_session_hours,
    password_reset_minutes,
)
from core.security import Role, ahash_password, averify_password, issue_token
from domains.admin import audit
from domains.admin import auth_repository as repo
from domains.admin.errors import (
    AdminExistsError,
    AdminInvalidCredentialsError,
    AdminLockedError,
    InvalidAdminRefreshError,
    InvalidAdminTokenError,
)
from domains.admin.models import (
    ACTIVE,
    DISABLED,
    INVITE,
    MFA_SETUP,
    PASSWORD_RESET,
    PENDING_MFA,
    Admin,
)
from workers import dispatch

ISSUER = "Paintacles Admin"
REFRESH_GRACE = timedelta(seconds=30)
RESEND_COOLDOWN = timedelta(seconds=60)
_dummy_hash: str | None = None


@dataclass(frozen=True)
class ClientInfo:
    device: str | None = None
    ip: str | None = None


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str
    expires_in: int


@dataclass(frozen=True)
class Enrolment:
    email: str
    totp_secret: str
    otpauth_uri: str


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _new_secret() -> str:
    return secrets.token_urlsafe(32)


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def _burn(password: str) -> None:
    """Spend the time of a real check so unknown emails cannot be told apart by timing."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = await ahash_password("not-a-real-password")
    await averify_password(_dummy_hash, password)


def _enrolment(admin: Admin) -> Enrolment:
    assert admin.totp_secret
    return Enrolment(
        email=admin.email,
        totp_secret=admin.totp_secret,
        otpauth_uri=totp.otpauth_uri(admin.totp_secret, admin.email, ISSUER),
    )


# -- accounts -------------------------------------------------------------------------------


async def create_admin(
    db: AsyncSession,
    *,
    email: str,
    name: str,
    password: str,
    role: str,
    invited_by_id: UUID | None = None,
) -> Enrolment:
    """A new admin in `pending_mfa` with a fresh authenticator secret. Shared by invitations
    and the bootstrap script."""
    if await repo.get_by_email(db, email) is not None:
        raise AdminExistsError(email)
    admin = Admin(
        email=email,
        name=name,
        password_hash=await ahash_password(password),
        role=role,
        status=PENDING_MFA,
        totp_secret=totp.new_secret(),
        invited_by_id=invited_by_id,
    )
    try:
        await repo.save(db, admin)
    except IntegrityError as exc:
        await db.rollback()
        raise AdminExistsError(email) from exc
    return _enrolment(admin)


async def _issue_link(
    db: AsyncSession,
    *,
    purpose: str,
    email: str,
    ttl: timedelta,
    admin_id: UUID | None = None,
    role: str | None = None,
    invited_by_id: UUID | None = None,
):
    now = datetime.now(UTC)
    raw = _new_secret()
    row = await repo.create_token(
        db,
        purpose=purpose,
        email=email,
        token_hash=_digest(raw),
        now=now,
        expires_at=now + ttl,
        admin_id=admin_id,
        role=role,
        invited_by_id=invited_by_id,
    )
    return row, raw


async def send_invite(
    db: AsyncSession, inviter: Admin, email: str, role: str, reason: str
) -> object:
    if await repo.get_by_email(db, email) is not None:
        raise AdminExistsError(email)
    now = datetime.now(UTC)
    await repo.void_tokens(db, INVITE, now, email=email)  # a new invitation replaces the old
    hours = admin_invite_hours()
    row, raw = await _issue_link(
        db,
        purpose=INVITE,
        email=email,
        ttl=timedelta(hours=hours),
        role=role,
        invited_by_id=inviter.id,
    )
    await dispatch.enqueue_admin_email(
        db,
        kind="invite",
        dedupe=f"invite:{row.id}",
        to_email=email,
        to_name="",
        link=f"{admin_base_url()}/accept-invite?token={raw}",
        role=role,
        invited_by=inviter.name,
        valid_hours=hours,
    )
    await audit.record(
        db, inviter, "invite_created", "invite", row.id, email=email, role=role, reason=reason
    )
    return row


async def accept_invite(db: AsyncSession, raw_token: str, name: str, password: str) -> Enrolment:
    now = datetime.now(UTC)
    row = await repo.consume_token(db, _digest(raw_token), INVITE, now)
    if row is None:
        raise InvalidAdminTokenError()
    enrolment = await create_admin(
        db,
        email=row.email,
        name=name,
        password=password,
        role=row.role or "admin",
        invited_by_id=row.invited_by_id,
    )
    created = await repo.get_by_email(db, row.email)
    assert created is not None
    await audit.record(db, created, "invite_accepted", "admin", created.id, role=created.role)
    return enrolment


async def send_mfa_setup(db: AsyncSession, admin: Admin) -> None:
    """Start authenticator re-enrolment: the old secret stops working, the admin is signed out
    everywhere, and a one-time link (emailed) lets them set up a new one after proving the
    password."""
    now = datetime.now(UTC)
    admin.totp_secret = None
    admin.totp_last_step = None
    admin.status = PENDING_MFA
    await repo.save(db, admin)
    await repo.revoke_sessions(db, admin.id, now, "mfa_reset")
    await repo.void_tokens(db, MFA_SETUP, now, admin_id=admin.id)
    hours = admin_invite_hours()
    row, raw = await _issue_link(
        db, purpose=MFA_SETUP, email=admin.email, ttl=timedelta(hours=hours), admin_id=admin.id
    )
    await dispatch.enqueue_admin_email(
        db,
        kind="mfa_reset",
        dedupe=f"mfa:{row.id}",
        to_email=admin.email,
        to_name=admin.name,
        link=f"{admin_base_url()}/mfa-setup?token={raw}",
        valid_hours=hours,
    )


async def mfa_setup(db: AsyncSession, raw_token: str, password: str) -> Enrolment:
    now = datetime.now(UTC)
    digest = _digest(raw_token)
    peeked = await repo.peek_token(db, digest, MFA_SETUP, now)
    if peeked is None or peeked.admin_id is None:
        raise InvalidAdminTokenError()
    admin = await repo.get_admin(db, peeked.admin_id)
    if admin is None or admin.status == DISABLED:
        raise InvalidAdminTokenError()
    await _check_password_only(db, admin, password)  # a wrong password leaves the link usable
    if await repo.consume_token(db, digest, MFA_SETUP, now) is None:
        raise InvalidAdminTokenError()
    admin.totp_secret = totp.new_secret()
    admin.totp_last_step = None
    await repo.save(db, admin)
    await audit.record(db, admin, "mfa_enrolled", "admin", admin.id)
    return _enrolment(admin)


# -- passwords ------------------------------------------------------------------------------


async def _check_password_only(db: AsyncSession, admin: Admin, password: str) -> None:
    await password_guard.check_password(
        db,
        admin,
        password,
        wrong=AdminInvalidCredentialsError,
        locked=AdminLockedError,
    )


async def change_password(
    db: AsyncSession, admin: Admin, current: str, new: str, keep_session: UUID | None
) -> None:
    await _check_password_only(db, admin, current)
    admin.password_hash = await ahash_password(new)
    await repo.save(db, admin)
    await repo.revoke_sessions(
        db, admin.id, datetime.now(UTC), "password_change", keep=keep_session
    )
    await audit.record(db, admin, "password_changed", "admin", admin.id)
    await dispatch.enqueue_admin_email(
        db,
        kind="password_changed",
        dedupe=f"pw:{admin.id}:{secrets.token_hex(6)}",
        to_email=admin.email,
        to_name=admin.name,
    )


async def forgot_password(db: AsyncSession, email: str) -> None:
    """Always quiet: an unknown or disabled address gets nothing, and so does a request within a
    minute of the last."""
    admin = await repo.get_by_email(db, email)
    if admin is None or admin.status == DISABLED:
        return
    now = datetime.now(UTC)
    if await repo.token_issued_since(db, PASSWORD_RESET, now - RESEND_COOLDOWN, email=email):
        return
    await repo.void_tokens(db, PASSWORD_RESET, now, admin_id=admin.id)
    minutes = password_reset_minutes()
    row, raw = await _issue_link(
        db, purpose=PASSWORD_RESET, email=email, ttl=timedelta(minutes=minutes), admin_id=admin.id
    )
    await dispatch.enqueue_admin_email(
        db,
        kind="password_reset",
        dedupe=f"reset:{row.id}",
        to_email=email,
        to_name=admin.name,
        link=f"{admin_base_url()}/reset-password?token={raw}",
        valid_minutes=minutes,
    )


async def reset_password(db: AsyncSession, raw_token: str, new_password: str) -> None:
    """Needs the emailed link; the authenticator is still required to sign in afterwards."""
    now = datetime.now(UTC)
    row = await repo.consume_token(db, _digest(raw_token), PASSWORD_RESET, now)
    if row is None or row.admin_id is None:
        raise InvalidAdminTokenError()
    admin = await repo.get_admin(db, row.admin_id)
    if admin is None or admin.status == DISABLED or admin.email != row.email:
        raise InvalidAdminTokenError()
    admin.password_hash = await ahash_password(new_password)
    password_guard.clear(admin)
    await repo.save(db, admin)
    await repo.revoke_sessions(db, admin.id, now, "password_reset")
    await audit.record(db, admin, "password_reset", "admin", admin.id)
    await dispatch.enqueue_admin_email(
        db,
        kind="password_changed",
        dedupe=f"pw:{admin.id}:{secrets.token_hex(6)}",
        to_email=admin.email,
        to_name=admin.name,
    )


# -- sign-in and sessions -------------------------------------------------------------------


async def login(
    db: AsyncSession, email: str, password: str, code: str, client: ClientInfo | None = None
) -> tuple[Admin, Tokens]:
    admin = await repo.get_by_email(db, email)
    if admin is None or admin.status == DISABLED or not admin.totp_secret:
        await _burn(password)
        raise AdminInvalidCredentialsError()
    try:
        password_guard.assert_not_locked(admin, AdminLockedError)
    except AdminLockedError:
        raise AdminInvalidCredentialsError() from None  # sign-in never says which accounts exist

    async def on_lock() -> None:
        await audit.record(db, admin, "account_locked", "admin", admin.id)

    if not await averify_password(admin.password_hash, password):
        await password_guard.fail(db, admin, AdminInvalidCredentialsError, on_lock)
    step = totp.verify(admin.totp_secret, code, admin.totp_last_step)
    if step is None:
        await password_guard.fail(db, admin, AdminInvalidCredentialsError, on_lock)
    assert step is not None
    admin.totp_last_step = step
    admin.status = ACTIVE  # the first valid code proves the authenticator is set up
    admin.last_login_at = datetime.now(UTC)
    password_guard.clear(admin)
    await repo.save(db, admin)
    tokens = await start_session(db, admin.id, client)
    await audit.record(
        db, admin, "login", "admin", admin.id, device=(client.device if client else None)
    )
    return admin, tokens


def _access(admin_id: UUID, session_id: UUID) -> tuple[str, int]:
    lifetime = timedelta(minutes=admin_access_minutes())
    token = issue_token(admin_id, Role.ADMIN, expires_in=lifetime, session_id=session_id)
    return token, int(lifetime.total_seconds())


async def start_session(
    db: AsyncSession, admin_id: UUID, client: ClientInfo | None = None
) -> Tokens:
    now = datetime.now(UTC)
    client = client or ClientInfo()
    await repo.purge_dead_sessions(db, admin_id, now)
    refresh = _new_secret()
    row = await repo.create_session(
        db,
        admin_id,
        _digest(refresh),
        now,
        now + timedelta(hours=admin_session_hours()),
        client.device,
        client.ip,
    )
    access, expires_in = _access(admin_id, row.id)
    return Tokens(access, refresh, expires_in)


async def refresh_session(
    db: AsyncSession, refresh_token: str, client: ClientInfo | None = None
) -> Tokens:
    now = datetime.now(UTC)
    old = _digest(refresh_token)
    fresh = _new_secret()
    won = await repo.rotate_refresh(
        db,
        old,
        _digest(fresh),
        now,
        now + timedelta(hours=admin_session_hours()),
        client.ip if client else None,
    )
    if won is None:
        stale = await repo.get_session_by_prev_hash(db, old)
        if (
            stale is not None
            and stale.revoked_at is None
            and stale.rotated_at is not None
            and now - _aware(stale.rotated_at) > REFRESH_GRACE
        ):
            await repo.revoke_sessions(db, stale.admin_id, now, "refresh_reuse", only=stale.id)
            await db.commit()  # the revocation must outlive the 401
        raise InvalidAdminRefreshError()
    session_id, admin_id = won
    # A disabled admin's refresh token must not mint access tokens.
    admin = await repo.get_admin(db, admin_id)
    if admin is None or admin.status != ACTIVE:
        raise InvalidAdminRefreshError()
    access, expires_in = _access(admin_id, session_id)
    return Tokens(access, fresh, expires_in)


async def end_session(db: AsyncSession, admin_id: UUID, session_id: UUID) -> None:
    await repo.revoke_sessions(db, admin_id, datetime.now(UTC), "logout", only=session_id)


async def end_all_sessions(
    db: AsyncSession, admin_id: UUID, reason: str = "logout_all", keep: UUID | None = None
) -> None:
    await repo.revoke_sessions(db, admin_id, datetime.now(UTC), reason, keep=keep)
