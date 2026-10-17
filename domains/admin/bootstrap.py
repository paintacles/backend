"""Break-glass operations for whoever holds the database: create the first owner (there is no
signup and no invitation without an existing admin) and recover a locked-out admin. Driven by
scripts/create_first_admin.py; kept here so it is tested like everything else."""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from core import password_guard, totp
from domains.admin import audit, auth_service
from domains.admin import auth_repository as repo
from domains.admin.models import ACTIVE, OWNER, PENDING_MFA

MIN_PASSWORD = 14
SCRIPT = ("script", "bootstrap-script")


class BootstrapError(Exception):
    pass


async def create_first_owner(
    db: AsyncSession, email: str, name: str, password: str
) -> auth_service.Enrolment:
    """The first owner, only while no admin exists. Starts in `pending_mfa`: the first sign-in
    with a code from the printed secret switches the account on."""
    email = email.strip().lower()
    if "@" not in email or not name.strip():
        raise BootstrapError("give a valid email and a name")
    if len(password) < MIN_PASSWORD:
        raise BootstrapError(f"the password needs at least {MIN_PASSWORD} characters")
    if await repo.count_admins(db) > 0:
        raise BootstrapError(
            "an admin already exists: invite people from the console (owners can) or use "
            "--reset-mfa / --unlock to recover one"
        )
    enrolment = await auth_service.create_admin(
        db, email=email, name=name.strip(), password=password, role=OWNER
    )
    created = await repo.get_by_email(db, email)
    assert created is not None
    await audit.record(
        db, (created.id, email), "first_owner_created", "admin", created.id, via=SCRIPT[0]
    )
    return enrolment


async def reset_mfa(db: AsyncSession, email: str) -> auth_service.Enrolment:
    """A new authenticator secret for an admin who lost theirs, printed for the operator to
    hand over. Sessions end; the account re-activates on the next valid code."""
    admin = await repo.get_by_email(db, email.strip().lower())
    if admin is None:
        raise BootstrapError("no admin with that email")
    admin.totp_secret = totp.new_secret()
    admin.totp_last_step = None
    if admin.status == ACTIVE:
        admin.status = PENDING_MFA
    await repo.save(db, admin)
    await repo.delete_backup_codes(db, admin.id)
    await repo.revoke_sessions(db, admin.id, datetime.now(UTC), "mfa_reset")
    await audit.record(db, (admin.id, admin.email), "mfa_reset", "admin", admin.id, via=SCRIPT[0])
    return auth_service.Enrolment(
        email=admin.email,
        totp_secret=admin.totp_secret,
        otpauth_uri=totp.otpauth_uri(admin.totp_secret, admin.email, auth_service.ISSUER),
    )


async def unlock(db: AsyncSession, email: str) -> None:
    admin = await repo.get_by_email(db, email.strip().lower())
    if admin is None:
        raise BootstrapError("no admin with that email")
    password_guard.clear(admin)
    await repo.save(db, admin)
    await audit.record(
        db, (admin.id, admin.email), "account_unlocked", "admin", admin.id, via=SCRIPT[0]
    )
