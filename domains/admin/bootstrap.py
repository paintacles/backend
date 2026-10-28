"""Break-glass operations for whoever holds the database: create the first owner (there is no
signup and no invitation without an existing admin) and recover a locked-out admin. Driven by
scripts/create_first_admin.py; kept here so it is tested like everything else."""

from sqlalchemy.ext.asyncio import AsyncSession

from core import password_guard
from domains.admin import audit, auth_service
from domains.admin import auth_repository as repo
from domains.admin.models import OWNER, Admin

MIN_PASSWORD = 14
SCRIPT = ("script", "bootstrap-script")


class BootstrapError(Exception):
    pass


async def create_first_owner(db: AsyncSession, email: str, name: str, password: str) -> Admin:
    """The first owner, only while no admin exists. Signs in with the password; the
    authenticator is theirs to switch on from their profile.

    :param db: Active asynchronous database session.
    :param email: Owner email address.
    :param name: Owner display name.
    :param password: Owner initial password.
    :return: Newly created owner Admin instance.
    """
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
    created = await auth_service.create_admin(
        db, email=email, name=name.strip(), password=password, role=OWNER
    )
    await audit.record(
        db, (created.id, email), "first_owner_created", "admin", created.id, via=SCRIPT[0]
    )
    return created


async def reset_mfa(db: AsyncSession, email: str) -> Admin:
    """Switch off the authenticator of an admin who lost it (the same reset an owner can do
    from the console). Sessions end; they sign in with their password and can set it up again
    from their profile.

    :param db: Active asynchronous database session.
    :param email: Admin email address.
    :return: Updated Admin instance with MFA disabled.
    """
    admin = await repo.get_by_email(db, email.strip().lower())
    if admin is None:
        raise BootstrapError("no admin with that email")
    await auth_service.reset_mfa(db, admin)
    await audit.record(db, (admin.id, admin.email), "mfa_reset", "admin", admin.id, via=SCRIPT[0])
    return admin


async def unlock(db: AsyncSession, email: str) -> None:
    """Clear failed login counters and lockout state for an admin account.

    :param db: Active asynchronous database session.
    :param email: Admin email address.
    """
    admin = await repo.get_by_email(db, email.strip().lower())
    if admin is None:
        raise BootstrapError("no admin with that email")
    password_guard.clear(admin)
    await repo.save(db, admin)
    await audit.record(
        db, (admin.id, admin.email), "account_unlocked", "admin", admin.id, via=SCRIPT[0]
    )
