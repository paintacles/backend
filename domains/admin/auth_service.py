"""Admin authentication: sign-in with a password (plus an authenticator code once the admin
has switched the authenticator on), rotating refresh sessions, invitations, the opt-in
authenticator and password recovery.

Sign-in checks the password, then, when the authenticator is on, the code; either failing counts
toward the same lockout (core.password_guard), and the counters only reset once both pass, so
knowing the password does not allow unlimited guessing of the six-digit code. A code works once
(its 30-second step is remembered). Unknown email, wrong password, wrong code, disabled account
and locked account all answer the same way. The one exception is the two-step sign-in: a right
password for an admin with the authenticator on, sent without a code, answers "code required"
(not counted as a failure) so the console can ask for the code in a second step. That tells
whoever typed it the password was right, which is how every two-step sign-in works.

The authenticator is on only once a code from its secret has been proven
(`Admin.totp_confirmed_at`): a setup started and never confirmed is not asked for at sign-in,
so it cannot lock anyone out.
"""

import hashlib
import ipaddress
import secrets
from collections.abc import Awaitable, Callable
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
    AdminMfaAlreadyEnabledError,
    AdminMfaNotEnabledError,
    AdminMfaNotStartedError,
    AdminMfaRequiredError,
    InvalidAdminRefreshError,
    InvalidAdminTokenError,
)
from domains.admin.models import (
    ACTIVE,
    DISABLED,
    INVITE,
    PASSWORD_RESET,
    Admin,
)
from workers import dispatch

ISSUER = "Paintacles Admin"
BACKUP_CODE_COUNT = 10
_BACKUP_ALPHABET = "abcdefghjkmnprstuvwxyz23456789"  # no look-alikes: i l o q 0 1
MAX_KNOWN_DEVICES = 30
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
class LoginResult:
    admin: Admin
    tokens: Tokens
    backup_codes_remaining: int


@dataclass(frozen=True)
class Enrolment:
    email: str
    totp_secret: str
    otpauth_uri: str


def _digest(secret: str) -> str:
    """Compute the SHA-256 hexadecimal digest of a secret string.

    :param secret: Raw secret string to hash.
    :return: Hexadecimal SHA-256 digest string.
    """
    return hashlib.sha256(secret.encode()).hexdigest()


def _new_secret() -> str:
    """Generate a high-entropy URL-safe random secret string.

    :return: URL-safe random string.
    """
    return secrets.token_urlsafe(32)


def _new_backup_code() -> str:
    """Generate a formatted 10-character backup code with hyphen.

    :return: Formatted backup code string in 'xxxxx-xxxxx' shape.
    """
    pick = "".join(secrets.choice(_BACKUP_ALPHABET) for _ in range(10))
    return f"{pick[:5]}-{pick[5:]}"


def _backup_form(raw: str) -> str | None:
    """The canonical `xxxxx-xxxxx` of something typed as a backup code, or None if it is not
    one (so a six-digit authenticator code never gets here).

    :param raw: Raw user-provided code string.
    :return: Canonical hyphenated backup code string, or None if invalid.
    """
    flat = "".join(ch for ch in raw.lower() if ch not in " -")
    if len(flat) != 10 or any(ch not in _BACKUP_ALPHABET for ch in flat):
        return None
    return f"{flat[:5]}-{flat[5:]}"


def _network(ip: str | None) -> str:
    """The caller's /24 (IPv4) or /48 (IPv6): a changing last octet is not a new place.

    :param ip: Client IP address string or None.
    :return: CIDR network string or 'unknown'.
    """
    try:
        addr = ipaddress.ip_address(ip or "")
    except ValueError:
        return "unknown"
    return str(ipaddress.ip_network(f"{addr}/{24 if addr.version == 4 else 48}", strict=False))


def fingerprint(client: ClientInfo | None) -> str:
    """Build a device and network fingerprint string from client information.

    :param client: Optional client information container.
    :return: Compound fingerprint string.
    """
    client = client or ClientInfo()
    return f"{client.device or 'unknown'}|{_network(client.ip)}"


def _aware(moment: datetime) -> datetime:
    """Ensure a datetime object has UTC timezone information.

    :param moment: Datetime instance.
    :return: UTC-aware datetime instance.
    """
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def _burn(password: str) -> None:
    """Spend the time of a real check so unknown emails cannot be told apart by timing.

    :param password: Provided password candidate.
    """
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = await ahash_password("not-a-real-password")
    await averify_password(_dummy_hash, password)


def _enrolment(admin: Admin) -> Enrolment:
    """Build an Enrolment container with secret and provisioning URI for an admin.

    :param admin: Admin model instance with totp_secret configured.
    :return: Enrolment container instance.
    """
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
) -> Admin:
    """A new active admin who signs in with their password; switching the authenticator on is
    theirs to do from their profile. Shared by invitations and the bootstrap script."""
    if await repo.get_by_email(db, email) is not None:
        raise AdminExistsError(email)
    admin = Admin(
        email=email,
        name=name,
        password_hash=await ahash_password(password),
        role=role,
        status=ACTIVE,
        invited_by_id=invited_by_id,
    )
    try:
        await repo.save(db, admin)
    except IntegrityError as exc:
        await db.rollback()
        raise AdminExistsError(email) from exc
    return admin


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


async def accept_invite(db: AsyncSession, raw_token: str, name: str, password: str) -> Admin:
    """Consume an invitation token to create and activate a new admin account.

    :param db: Active asynchronous database session.
    :param raw_token: Plaintext token string from invitation link.
    :param name: Admin display name.
    :param password: Chosen account password.
    :return: Newly created Admin record.
    """
    now = datetime.now(UTC)
    row = await repo.consume_token(db, _digest(raw_token), INVITE, now)
    if row is None:
        raise InvalidAdminTokenError()
    created = await create_admin(
        db,
        email=row.email,
        name=name,
        password=password,
        role=row.role or "admin",
        invited_by_id=row.invited_by_id,
    )
    await audit.record(db, created, "invite_accepted", "admin", created.id, role=created.role)
    return created


# -- authenticator (opt-in) ----------------------------------------------------------------


async def begin_mfa(db: AsyncSession, admin: Admin, password: str) -> Enrolment:
    """Start switching the authenticator on: a fresh secret to add to an app (shown once). It is
    not asked for at sign-in until `confirm_mfa` proves a code from it; starting again replaces
    an unconfirmed secret.

    :param db: Active asynchronous database session.
    :param admin: Admin model instance.
    :param password: Current admin password for verification.
    :return: Enrolment container with secret and provisioning URI.
    """
    if admin.totp_confirmed_at is not None:
        raise AdminMfaAlreadyEnabledError()
    await _check_password_only(db, admin, password)
    admin.totp_secret = totp.new_secret()
    admin.totp_last_step = None
    await repo.save(db, admin)
    await audit.record(db, admin, "mfa_setup_started", "admin", admin.id)
    return _enrolment(admin)


async def confirm_mfa(db: AsyncSession, admin: Admin, code: str) -> list[str]:
    """Prove a code from the pending secret: the authenticator is on from now, and the admin
    gets their backup codes (returned once).

    :param db: Active asynchronous database session.
    :param admin: Admin model instance.
    :param code: Six-digit authenticator code to verify.
    :return: List of generated plaintext recovery backup codes.
    """
    if admin.totp_confirmed_at is not None:
        raise AdminMfaAlreadyEnabledError()
    if not admin.totp_secret:
        raise AdminMfaNotStartedError()
    password_guard.assert_not_locked(admin, AdminLockedError)
    step = totp.verify(admin.totp_secret, code, admin.totp_last_step)
    if step is None:
        await password_guard.fail(db, admin, AdminInvalidCredentialsError)
    admin.totp_last_step = step
    admin.totp_confirmed_at = datetime.now(UTC)
    await repo.save(db, admin)
    codes = await issue_backup_codes(db, admin)
    await audit.record(db, admin, "mfa_enabled", "admin", admin.id)
    await dispatch.enqueue_admin_email(
        db,
        kind="mfa_enabled",
        dedupe=f"mfa-on:{admin.id}:{secrets.token_hex(6)}",
        to_email=admin.email,
        to_name=admin.name,
    )
    return codes


async def disable_mfa(
    db: AsyncSession, admin: Admin, password: str, code: str, keep_session: UUID | None
) -> None:
    """Switch the authenticator off: needs the password and a second factor (an authenticator
    code or an unused backup code). The admin's other sessions end; this one stays."""
    if admin.totp_confirmed_at is None:
        raise AdminMfaNotEnabledError()
    await _check_password_only(db, admin, password)
    await _check_second_factor(db, admin, code)
    await _switch_off_mfa(db, admin)
    await repo.revoke_sessions(db, admin.id, datetime.now(UTC), "mfa_disabled", keep=keep_session)
    await audit.record(db, admin, "mfa_disabled", "admin", admin.id)
    await dispatch.enqueue_admin_email(
        db,
        kind="mfa_disabled",
        dedupe=f"mfa-off:{admin.id}:{secrets.token_hex(6)}",
        to_email=admin.email,
        to_name=admin.name,
    )


async def reset_mfa(db: AsyncSession, admin: Admin) -> None:
    """Switch someone's authenticator off for them (an owner, or the bootstrap script, for an
    admin who lost it). They are signed out everywhere and told by email; they sign in with
    their password and can set the authenticator up again from their profile.

    :param db: Active asynchronous database session.
    :param admin: Target Admin model instance.
    """
    await _switch_off_mfa(db, admin)
    await repo.revoke_sessions(db, admin.id, datetime.now(UTC), "mfa_reset")
    await dispatch.enqueue_admin_email(
        db,
        kind="mfa_reset",
        dedupe=f"mfa:{admin.id}:{secrets.token_hex(6)}",
        to_email=admin.email,
        to_name=admin.name,
    )


async def _switch_off_mfa(db: AsyncSession, admin: Admin) -> None:
    """Clear MFA secret, step, confirmation timestamp, and delete backup codes.

    :param db: Active asynchronous database session.
    :param admin: Admin model instance.
    """
    admin.totp_secret = None
    admin.totp_last_step = None
    admin.totp_confirmed_at = None
    await repo.save(db, admin)
    await repo.delete_backup_codes(db, admin.id)  # they belong to the authenticator


async def _check_second_factor(
    db: AsyncSession,
    admin: Admin,
    code: str | None,
    on_lock: Callable[[], Awaitable[None]] | None = None,
) -> bool:
    """An authenticator code or an unused backup code; a wrong or missing one counts toward the
    lockout. True when a backup code was spent."""
    backup = _backup_form(code or "")
    if backup is not None:
        if not await repo.spend_backup_code(db, admin.id, _digest(backup), datetime.now(UTC)):
            await password_guard.fail(db, admin, AdminInvalidCredentialsError, on_lock)
        return True
    step = totp.verify(admin.totp_secret or "", code or "", admin.totp_last_step)
    if step is None:
        await password_guard.fail(db, admin, AdminInvalidCredentialsError, on_lock)
    admin.totp_last_step = step
    return False


# -- passwords ------------------------------------------------------------------------------


async def _check_password_only(db: AsyncSession, admin: Admin, password: str) -> None:
    """Verify an admin's password without affecting TOTP state.

    :param db: Active asynchronous database session.
    :param admin: Admin model instance.
    :param password: Password candidate string.
    """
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
    minute of the last.

    :param db: Active asynchronous database session.
    :param email: Admin email address string.
    """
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
    """Needs the emailed link. An admin with the authenticator on still needs a code (or a
    backup code) to sign in afterwards.

    :param db: Active asynchronous database session.
    :param raw_token: Plaintext token received in reset email.
    :param new_password: New password string to set.
    """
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


# -- backup codes ---------------------------------------------------------------------------


async def issue_backup_codes(db: AsyncSession, admin: Admin) -> list[str]:
    """A fresh set of single-use recovery codes; any older codes stop working. Returned once,
    stored only as hashes.

    :param db: Active asynchronous database session.
    :param admin: Admin model instance.
    :return: List of generated plaintext recovery backup codes.
    """
    codes = [_new_backup_code() for _ in range(BACKUP_CODE_COUNT)]
    await repo.replace_backup_codes(db, admin.id, [_digest(c) for c in codes], datetime.now(UTC))
    return codes


async def regenerate_backup_codes(
    db: AsyncSession, admin: Admin, password: str, code: str
) -> list[str]:
    """Needs the password and a current authenticator code (a backup code will not do: this is
    how you replace them). An admin without the authenticator has no backup codes."""
    if admin.totp_confirmed_at is None:
        raise AdminMfaNotEnabledError()
    await _check_password_only(db, admin, password)
    step = totp.verify(admin.totp_secret or "", code, admin.totp_last_step)
    if step is None:
        await password_guard.fail(db, admin, AdminInvalidCredentialsError)
    admin.totp_last_step = step
    await repo.save(db, admin)
    codes = await issue_backup_codes(db, admin)
    await audit.record(db, admin, "backup_codes_regenerated", "admin", admin.id)
    return codes


# -- sign-in and sessions -------------------------------------------------------------------


async def login(
    db: AsyncSession,
    email: str,
    password: str,
    code: str | None,
    client: ClientInfo | None = None,
) -> LoginResult:
    admin = await repo.get_by_email(db, email)
    if admin is None or admin.status == DISABLED:
        await _burn(password)
        raise AdminInvalidCredentialsError()
    try:
        password_guard.assert_not_locked(admin, AdminLockedError)
    except AdminLockedError:
        raise AdminInvalidCredentialsError() from None  # sign-in never says which accounts exist

    async def on_lock() -> None:
        """Record an audit log entry when account reaches maximum failed attempts."""
        await audit.record(db, admin, "account_locked", "admin", admin.id)

    if not await averify_password(admin.password_hash, password):
        await password_guard.fail(db, admin, AdminInvalidCredentialsError, on_lock)
    used_backup = False
    if admin.totp_confirmed_at is not None:  # an unconfirmed setup is never asked for
        if not (code or "").strip():
            # Second step: the password stands, ask for the code. Not a failure: the next request
            # carries the code, and every wrong code still counts toward the lockout.
            raise AdminMfaRequiredError()
        used_backup = await _check_second_factor(db, admin, code, on_lock)
    now = datetime.now(UTC)
    admin.last_login_at = now
    password_guard.clear(admin)
    await repo.save(db, admin)
    tokens = await start_session(db, admin.id, client)
    await audit.record(
        db,
        admin,
        "login_backup_code" if used_backup else "login",
        "admin",
        admin.id,
        device=(client.device if client else None),
    )
    await _announce_device(db, admin, client)
    remaining = await repo.count_backup_codes(db, admin.id)
    if used_backup:
        await dispatch.enqueue_admin_email(
            db,
            kind="backup_code_used",
            dedupe=f"backup:{admin.id}:{secrets.token_hex(6)}",
            to_email=admin.email,
            to_name=admin.name,
            remaining=remaining,
        )
    return LoginResult(admin, tokens, remaining)


async def _announce_device(db: AsyncSession, admin: Admin, client: ClientInfo | None) -> None:
    """Remember where this sign-in came from; a place never seen before (other than on the very
    first sign-in) earns the admin an email, so a stolen credential does not go unnoticed.

    :param db: Active asynchronous database session.
    :param admin: Admin model instance.
    :param client: Client device and IP metadata.
    """
    seen = list(admin.known_devices or [])
    current = fingerprint(client)
    if current in seen:
        return
    admin.known_devices = [*seen, current][-MAX_KNOWN_DEVICES:]
    await repo.save(db, admin)
    if seen:
        await dispatch.enqueue_admin_email(
            db,
            kind="new_signin",
            dedupe=f"signin:{admin.id}:{secrets.token_hex(6)}",
            to_email=admin.email,
            to_name=admin.name,
            device=(client.device if client else None) or "an unknown device",
            network=_network(client.ip if client else None),
        )


def _access(admin_id: UUID, session_id: UUID) -> tuple[str, int]:
    """Issue a signed JWT access token for an admin session.

    :param admin_id: Admin account UUID.
    :param session_id: Session UUID.
    :return: Tuple of (encoded_jwt_token, expires_in_seconds).
    """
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
    """Revoke a specific active admin session on logout.

    :param db: Active asynchronous database session.
    :param admin_id: Admin account UUID.
    :param session_id: Session UUID to revoke.
    """
    await repo.revoke_sessions(db, admin_id, datetime.now(UTC), "logout", only=session_id)


async def end_all_sessions(
    db: AsyncSession, admin_id: UUID, reason: str = "logout_all", keep: UUID | None = None
) -> None:
    await repo.revoke_sessions(db, admin_id, datetime.now(UTC), reason, keep=keep)


async def list_sessions(db: AsyncSession, admin_id: UUID) -> list:
    """List all currently active sessions for an admin account.

    :param db: Active asynchronous database session.
    :param admin_id: Admin account UUID.
    :return: List of active AdminSession records.
    """
    return await repo.list_sessions(db, admin_id, datetime.now(UTC))


async def revoke_device(db: AsyncSession, admin: Admin, session_id: UUID) -> bool:
    """End one of the admin's own sign-ins. False when it is not one of their live sessions.

    :param db: Active asynchronous database session.
    :param admin: Admin model instance.
    :param session_id: Session UUID to revoke.
    :return: True if session was revoked, False if not found or already inactive.
    """
    now = datetime.now(UTC)
    row = await repo.get_session(db, session_id, admin.id)
    if row is None or row.revoked_at is not None or _aware(row.expires_at) <= now:
        return False
    await repo.revoke_sessions(db, admin.id, now, "device_revoked", only=session_id)
    await audit.record(db, admin, "device_revoked", "session", session_id)
    return True
