"""Admin account data access: accounts, emailed links, sessions, audit log. ORM only."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from domains.admin.models import (
    ACTIVE,
    OWNER,
    Admin,
    AdminAuditLog,
    AdminBackupCode,
    AdminSession,
    AdminToken,
)

# -- accounts -------------------------------------------------------------------------------


async def get_admin(db: AsyncSession, admin_id: UUID) -> Admin | None:
    """Fetch an admin account by primary key UUID.

    :param db: Active asynchronous database session.
    :param admin_id: Admin account UUID.
    :return: Admin record or None if not found.
    """
    return await db.get(Admin, admin_id)


async def get_by_email(db: AsyncSession, email: str) -> Admin | None:
    """Fetch an admin account by unique email address.

    :param db: Active asynchronous database session.
    :param email: Admin email address string.
    :return: Admin record or None if not found.
    """
    result = await db.execute(select(Admin).where(Admin.email == email))
    return result.scalar_one_or_none()


async def list_admins(db: AsyncSession) -> list[Admin]:
    """List all admin accounts ordered by creation timestamp and ID.

    :param db: Active asynchronous database session.
    :return: List of all Admin records.
    """
    result = await db.execute(select(Admin).order_by(Admin.created_at, Admin.id))
    return list(result.scalars())


async def count_admins(db: AsyncSession) -> int:
    """Count the total number of admin accounts in the database.

    :param db: Active asynchronous database session.
    :return: Total admin account count.
    """
    return await db.scalar(select(func.count()).select_from(Admin)) or 0


async def count_active_owners(db: AsyncSession) -> int:
    """Count active admin accounts holding the owner role.

    :param db: Active asynchronous database session.
    :return: Number of active owner accounts.
    """
    return (
        await db.scalar(
            select(func.count())
            .select_from(Admin)
            .where(Admin.role == OWNER, Admin.status == ACTIVE)
        )
        or 0
    )


async def save(db: AsyncSession, instance: object) -> None:
    """Add, flush, and refresh a database model instance.

    :param db: Active asynchronous database session.
    :param instance: SQLAlchemy model instance to persist.
    """
    db.add(instance)
    await db.flush()
    await db.refresh(instance)


# -- emailed links --------------------------------------------------------------------------


async def create_token(
    db: AsyncSession,
    *,
    purpose: str,
    email: str,
    token_hash: str,
    now: datetime,
    expires_at: datetime,
    admin_id: UUID | None = None,
    role: str | None = None,
    invited_by_id: UUID | None = None,
) -> AdminToken:
    row = AdminToken(
        purpose=purpose,
        email=email,
        token_hash=token_hash,
        admin_id=admin_id,
        role=role,
        invited_by_id=invited_by_id,
        expires_at=expires_at,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    await db.flush()
    return row


async def void_tokens(
    db: AsyncSession,
    purpose: str,
    now: datetime,
    *,
    email: str | None = None,
    admin_id: UUID | None = None,
) -> None:
    query = update(AdminToken).where(AdminToken.purpose == purpose, AdminToken.used_at.is_(None))
    if email is not None:
        query = query.where(AdminToken.email == email)
    if admin_id is not None:
        query = query.where(AdminToken.admin_id == admin_id)
    await db.execute(query.values(used_at=now))


async def consume_token(
    db: AsyncSession, token_hash: str, purpose: str, now: datetime
) -> AdminToken | None:
    result = await db.execute(
        update(AdminToken)
        .where(
            AdminToken.token_hash == token_hash,
            AdminToken.purpose == purpose,
            AdminToken.used_at.is_(None),
            AdminToken.expires_at > now,
        )
        .values(used_at=now)
        .execution_options(synchronize_session=False)
        .returning(AdminToken.id)
    )
    token_id = result.scalar_one_or_none()
    return await db.get(AdminToken, token_id) if token_id else None


async def peek_token(
    db: AsyncSession, token_hash: str, purpose: str, now: datetime
) -> AdminToken | None:
    result = await db.execute(
        select(AdminToken).where(
            AdminToken.token_hash == token_hash,
            AdminToken.purpose == purpose,
            AdminToken.used_at.is_(None),
            AdminToken.expires_at > now,
        )
    )
    return result.scalar_one_or_none()


async def token_issued_since(
    db: AsyncSession, purpose: str, since: datetime, *, email: str
) -> bool:
    found = await db.scalar(
        select(AdminToken.id)
        .where(
            AdminToken.purpose == purpose,
            AdminToken.email == email,
            AdminToken.created_at > since,
        )
        .limit(1)
    )
    return found is not None


async def list_pending_invites(db: AsyncSession, now: datetime) -> list[AdminToken]:
    """List unexpired, unused admin invitation tokens.

    :param db: Active asynchronous database session.
    :param now: Current UTC timestamp for expiry evaluation.
    :return: List of pending invitation AdminToken records.
    """
    result = await db.execute(
        select(AdminToken)
        .where(
            AdminToken.purpose == "invite",
            AdminToken.used_at.is_(None),
            AdminToken.expires_at > now,
        )
        .order_by(AdminToken.created_at.desc())
    )
    return list(result.scalars())


async def get_token(db: AsyncSession, token_id: UUID) -> AdminToken | None:
    """Fetch an admin auth or verification token by its primary key UUID.

    :param db: Active asynchronous database session.
    :param token_id: Token primary key UUID.
    :return: AdminToken record or None if not found.
    """
    return await db.get(AdminToken, token_id)


# -- sessions -------------------------------------------------------------------------------


async def create_session(
    db: AsyncSession,
    admin_id: UUID,
    refresh_hash: str,
    now: datetime,
    expires_at: datetime,
    device: str | None,
    ip_address: str | None,
) -> AdminSession:
    row = AdminSession(
        admin_id=admin_id,
        refresh_hash=refresh_hash,
        expires_at=expires_at,
        device=device,
        ip_address=ip_address,
        last_used_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    await db.flush()
    return row


async def purge_dead_sessions(db: AsyncSession, admin_id: UUID, now: datetime) -> None:
    """Delete expired or revoked sessions for a specific admin.

    :param db: Active asynchronous database session.
    :param admin_id: Admin account UUID.
    :param now: Current UTC timestamp for expiry evaluation.
    """
    await db.execute(
        delete(AdminSession).where(
            AdminSession.admin_id == admin_id,
            (AdminSession.expires_at <= now) | AdminSession.revoked_at.is_not(None),
        )
    )


async def session_is_live(
    db: AsyncSession, session_id: UUID, admin_id: UUID, now: datetime
) -> bool:
    """The session is unrevoked and unexpired AND its admin is still active."""
    found = await db.scalar(
        select(AdminSession.id)
        .join(Admin, Admin.id == AdminSession.admin_id)
        .where(
            AdminSession.id == session_id,
            AdminSession.admin_id == admin_id,
            AdminSession.revoked_at.is_(None),
            AdminSession.expires_at > now,
            Admin.status == ACTIVE,
        )
    )
    return found is not None


async def rotate_refresh(
    db: AsyncSession,
    old_hash: str,
    new_hash: str,
    now: datetime,
    expires_at: datetime,
    ip_address: str | None,
) -> tuple[UUID, UUID] | None:
    result = await db.execute(
        update(AdminSession)
        .where(
            AdminSession.refresh_hash == old_hash,
            AdminSession.revoked_at.is_(None),
            AdminSession.expires_at > now,
        )
        .values(
            refresh_hash=new_hash,
            prev_refresh_hash=old_hash,
            rotated_at=now,
            expires_at=expires_at,
            last_used_at=now,
            ip_address=func.coalesce(ip_address, AdminSession.ip_address),
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
        .returning(AdminSession.id, AdminSession.admin_id)
    )
    row = result.first()
    return (row.id, row.admin_id) if row else None


async def get_session_by_prev_hash(db: AsyncSession, prev_hash: str) -> AdminSession | None:
    """Fetch an admin session by its previous refresh token hash.

    :param db: Active asynchronous database session.
    :param prev_hash: SHA-256 digest of previous refresh token.
    :return: Matching AdminSession record or None.
    """
    result = await db.execute(
        select(AdminSession).where(AdminSession.prev_refresh_hash == prev_hash)
    )
    return result.scalar_one_or_none()


async def revoke_sessions(
    db: AsyncSession,
    admin_id: UUID,
    now: datetime,
    reason: str,
    *,
    only: UUID | None = None,
    keep: UUID | None = None,
) -> None:
    query = update(AdminSession).where(
        AdminSession.admin_id == admin_id, AdminSession.revoked_at.is_(None)
    )
    if only is not None:
        query = query.where(AdminSession.id == only)
    if keep is not None:
        query = query.where(AdminSession.id != keep)
    await db.execute(query.values(revoked_at=now, revoked_reason=reason))


async def list_sessions(db: AsyncSession, admin_id: UUID, now: datetime) -> list[AdminSession]:
    """List all active, unrevoked sessions for an admin ordered by last used time.

    :param db: Active asynchronous database session.
    :param admin_id: Admin account UUID.
    :param now: Current UTC timestamp for expiry evaluation.
    :return: List of active AdminSession records.
    """
    result = await db.execute(
        select(AdminSession)
        .where(
            AdminSession.admin_id == admin_id,
            AdminSession.revoked_at.is_(None),
            AdminSession.expires_at > now,
        )
        .order_by(AdminSession.last_used_at.desc(), AdminSession.id)
    )
    return list(result.scalars())


async def get_session(db: AsyncSession, session_id: UUID, admin_id: UUID) -> AdminSession | None:
    """Fetch a specific session belonging to an admin by session ID.

    :param db: Active asynchronous database session.
    :param session_id: Session primary key UUID.
    :param admin_id: Admin account UUID.
    :return: Matching AdminSession record or None.
    """
    result = await db.execute(
        select(AdminSession).where(AdminSession.id == session_id, AdminSession.admin_id == admin_id)
    )
    return result.scalar_one_or_none()


# -- backup codes ---------------------------------------------------------------------------


async def replace_backup_codes(
    db: AsyncSession, admin_id: UUID, hashes: list[str], now: datetime
) -> None:
    await db.execute(delete(AdminBackupCode).where(AdminBackupCode.admin_id == admin_id))
    db.add_all(
        AdminBackupCode(admin_id=admin_id, code_hash=h, created_at=now, updated_at=now)
        for h in hashes
    )
    await db.flush()


async def delete_backup_codes(db: AsyncSession, admin_id: UUID) -> None:
    """Delete all stored MFA backup codes for an admin.

    :param db: Active asynchronous database session.
    :param admin_id: Admin account UUID.
    """
    await db.execute(delete(AdminBackupCode).where(AdminBackupCode.admin_id == admin_id))


async def spend_backup_code(
    db: AsyncSession, admin_id: UUID, code_hash: str, now: datetime
) -> bool:
    """True for exactly one caller: the update only matches an unused code."""
    result = await db.execute(
        update(AdminBackupCode)
        .where(
            AdminBackupCode.admin_id == admin_id,
            AdminBackupCode.code_hash == code_hash,
            AdminBackupCode.used_at.is_(None),
        )
        .values(used_at=now, updated_at=now)
        .execution_options(synchronize_session=False)
        .returning(AdminBackupCode.id)
    )
    return result.scalar_one_or_none() is not None


async def count_backup_codes(db: AsyncSession, admin_id: UUID) -> int:
    """Count remaining unused MFA backup codes for an admin.

    :param db: Active asynchronous database session.
    :param admin_id: Admin account UUID.
    :return: Number of remaining unused backup codes.
    """
    return (
        await db.scalar(
            select(func.count())
            .select_from(AdminBackupCode)
            .where(AdminBackupCode.admin_id == admin_id, AdminBackupCode.used_at.is_(None))
        )
        or 0
    )


# -- audit ----------------------------------------------------------------------------------


async def add_audit(
    db: AsyncSession,
    *,
    admin_id: UUID | None,
    admin_email: str,
    action: str,
    target_type: str | None,
    target_id: str | None,
    meta: dict,
    now: datetime,
) -> None:
    db.add(
        AdminAuditLog(
            admin_id=admin_id,
            admin_email=admin_email,
            action=action,
            target_type=target_type,
            target_id=target_id,
            meta=meta,
            created_at=now,
        )
    )
    await db.flush()


async def list_audit(
    db: AsyncSession,
    limit: int,
    offset: int,
    *,
    action: str | None = None,
    admin_id: UUID | None = None,
) -> tuple[list[AdminAuditLog], int]:
    query = select(AdminAuditLog)
    count = select(func.count()).select_from(AdminAuditLog)
    if action:
        query = query.where(AdminAuditLog.action == action)
        count = count.where(AdminAuditLog.action == action)
    if admin_id:
        query = query.where(AdminAuditLog.admin_id == admin_id)
        count = count.where(AdminAuditLog.admin_id == admin_id)
    rows = await db.execute(
        query.order_by(AdminAuditLog.created_at.desc(), AdminAuditLog.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows.scalars()), await db.scalar(count) or 0
