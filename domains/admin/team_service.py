"""Managing the admin team: who may sign in and with what role. Owners only. Every change is
reasoned + confirmed (like every admin write) and lands in the audit log."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from domains.admin import audit, auth_service
from domains.admin import auth_repository as repo
from domains.admin.errors import (
    AdminNotFoundError,
    InvalidAdminTokenError,
    TeamRuleError,
    UnconfirmedError,
)
from domains.admin.models import ACTIVE, DISABLED, INVITE, OWNER, Admin, AdminToken


def need_confirmation(confirmed: bool) -> None:
    """Raise UnconfirmedError if explicit confirmation is missing.

    :param confirmed: Boolean flag indicating explicit confirmation.
    :return: None.
    """
    if not confirmed:
        raise UnconfirmedError()


async def _target(db: AsyncSession, admin_id: UUID) -> Admin:
    """Retrieve an admin by ID or raise AdminNotFoundError.

    :param db: Database session.
    :param admin_id: Admin UUID.
    :return: Admin model instance.
    """
    admin = await repo.get_admin(db, admin_id)
    if admin is None:
        raise AdminNotFoundError(admin_id)
    return admin


async def _keeps_an_owner(db: AsyncSession, target: Admin) -> None:
    """Ensure that an operation leaves at least one active owner in the system.

    The console must always have at least one active owner left.

    :param db: Database session.
    :param target: Admin model being evaluated.
    :return: None.
    """
    if target.role == OWNER and target.status == ACTIVE and await repo.count_active_owners(db) <= 1:
        raise TeamRuleError("last_owner", "There must always be at least one active owner")


async def list_team(db: AsyncSession) -> tuple[list[Admin], list[AdminToken]]:
    """Retrieve all existing admin records and pending unexpired invites.

    :param db: Database session.
    :return: Tuple containing lists of admins and pending invite tokens.
    """
    return await repo.list_admins(db), await repo.list_pending_invites(db, datetime.now(UTC))


async def invite(
    db: AsyncSession, actor: Admin, email: str, role: str, reason: str, confirmed: bool
):
    need_confirmation(confirmed)
    return await auth_service.send_invite(db, actor, email, role, reason)


async def revoke_invite(
    db: AsyncSession, actor: Admin, invite_id: UUID, reason: str, confirmed: bool
) -> None:
    need_confirmation(confirmed)
    row = await repo.get_token(db, invite_id)
    now = datetime.now(UTC)
    if row is None or row.purpose != INVITE or row.used_at is not None:
        raise InvalidAdminTokenError()
    row.used_at = now
    await db.flush()
    await audit.record(
        db, actor, "invite_revoked", "invite", row.id, email=row.email, reason=reason
    )


async def change_role(
    db: AsyncSession, actor: Admin, target_id: UUID, role: str, reason: str, confirmed: bool
) -> Admin:
    need_confirmation(confirmed)
    target = await _target(db, target_id)
    if target.id == actor.id:
        raise TeamRuleError("self_change", "You cannot change your own role")
    if target.role == role:
        return target
    if role != OWNER:
        await _keeps_an_owner(db, target)
    previous = target.role
    target.role = role
    await repo.save(db, target)
    await audit.record(
        db, actor, "role_changed", "admin", target.id, previous=previous, role=role, reason=reason
    )
    return target


async def disable(
    db: AsyncSession, actor: Admin, target_id: UUID, reason: str, confirmed: bool
) -> Admin:
    """Stops sign-in and ends every session now (their tokens die with the session)."""
    need_confirmation(confirmed)
    target = await _target(db, target_id)
    if target.id == actor.id:
        raise TeamRuleError("self_change", "You cannot disable yourself")
    if target.status == DISABLED:
        return target
    await _keeps_an_owner(db, target)
    target.status = DISABLED
    await repo.save(db, target)
    await repo.revoke_sessions(db, target.id, datetime.now(UTC), "admin_disabled")
    await audit.record(db, actor, "admin_disabled", "admin", target.id, reason=reason)
    return target


async def enable(
    db: AsyncSession, actor: Admin, target_id: UUID, reason: str, confirmed: bool
) -> Admin:
    need_confirmation(confirmed)
    target = await _target(db, target_id)
    if target.status != DISABLED:
        return target
    target.status = ACTIVE
    await repo.save(db, target)
    await audit.record(db, actor, "admin_enabled", "admin", target.id, reason=reason)
    return target


async def reset_mfa(
    db: AsyncSession, actor: Admin, target_id: UUID, reason: str, confirmed: bool
) -> Admin:
    need_confirmation(confirmed)
    target = await _target(db, target_id)
    if target.status == DISABLED:
        raise TeamRuleError("admin_disabled", "Enable the admin first")
    await auth_service.reset_mfa(db, target)
    await audit.record(db, actor, "mfa_reset", "admin", target.id, reason=reason)
    return target


async def sign_out(
    db: AsyncSession, actor: Admin, target_id: UUID, reason: str, confirmed: bool
) -> None:
    need_confirmation(confirmed)
    target = await _target(db, target_id)
    await auth_service.end_all_sessions(db, target.id, reason="signed_out_by_owner")
    await audit.record(db, actor, "admin_signed_out", "admin", target.id, reason=reason)
