"""Customer data access. ORM only; address reads always carry the owner."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete as sql_delete
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from domains.customers.models import (
    Address,
    AgentToken,
    AuthSession,
    AuthToken,
    Customer,
)


async def get_customer(db: AsyncSession, customer_id: UUID) -> Customer | None:
    return await db.get(Customer, customer_id)


async def get_by_email(db: AsyncSession, email: str) -> Customer | None:
    result = await db.execute(select(Customer).where(Customer.email == email))
    return result.scalar_one_or_none()


async def email_taken(db: AsyncSession, email: str, except_id: UUID | None = None) -> bool:
    query = select(Customer.id).where(Customer.email == email)
    if except_id is not None:
        query = query.where(Customer.id != except_id)
    return (await db.execute(query.limit(1))).scalar_one_or_none() is not None


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    for instance in instances:
        await db.refresh(instance)


async def get_address(db: AsyncSession, customer_id: UUID, address_id: UUID) -> Address | None:
    result = await db.execute(
        select(Address).where(Address.id == address_id, Address.customer_id == customer_id)
    )
    return result.scalar_one_or_none()


async def list_addresses(
    db: AsyncSession, customer_id: UUID, limit: int, offset: int
) -> tuple[list[Address], int]:
    result = await db.execute(
        select(Address)
        .where(Address.customer_id == customer_id)
        .order_by(Address.created_at, Address.id)
        .limit(limit)
        .offset(offset)
    )
    total = await db.scalar(
        select(func.count()).select_from(Address).where(Address.customer_id == customer_id)
    )
    return list(result.scalars()), total or 0


async def clear_default(db: AsyncSession, customer_id: UUID) -> None:
    await db.execute(
        update(Address)
        .where(Address.customer_id == customer_id, Address.is_default.is_(True))
        .values(is_default=False)
    )
    await db.flush()


async def delete(db: AsyncSession, instance: object) -> None:
    await db.delete(instance)
    await db.flush()


async def count_addresses(db: AsyncSession, customer_id: UUID) -> int:
    return (
        await db.scalar(
            select(func.count()).select_from(Address).where(Address.customer_id == customer_id)
        )
        or 0
    )


async def get_default_address(db: AsyncSession, customer_id: UUID) -> Address | None:
    result = await db.execute(
        select(Address)
        .where(Address.customer_id == customer_id)
        .order_by(Address.is_default.desc(), Address.created_at, Address.id)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def search_customers(
    db: AsyncSession, email_prefix: str | None, limit: int, offset: int
) -> tuple[list[Customer], int]:
    query = select(Customer)
    count = select(func.count()).select_from(Customer)
    if email_prefix:
        like = (
            email_prefix.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        )
        query = query.where(Customer.email.like(like, escape="\\"))
        count = count.where(Customer.email.like(like, escape="\\"))
    rows = await db.execute(
        query.order_by(Customer.created_at.desc(), Customer.id).limit(limit).offset(offset)
    )
    return list(rows.scalars()), await db.scalar(count) or 0


async def log_access(db: AsyncSession, customer_id: UUID, admin_actor: str, field: str) -> None:
    from domains.customers.models import CustomerAccessLog

    db.add(CustomerAccessLog(customer_id=customer_id, admin_actor=admin_actor, field=field))
    await db.flush()


# -- sessions ------------------------------------------------------------------------------


async def create_session(
    db: AsyncSession,
    customer_id: UUID,
    refresh_hash: str,
    now: datetime,
    expires_at: datetime,
    device: str | None = None,
    ip_address: str | None = None,
) -> AuthSession:
    row = AuthSession(
        customer_id=customer_id,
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


async def purge_dead_sessions(db: AsyncSession, customer_id: UUID, now: datetime) -> None:
    """Expired or revoked sessions of this customer are of no further use."""
    await db.execute(
        sql_delete(AuthSession).where(
            AuthSession.customer_id == customer_id,
            or_(AuthSession.expires_at <= now, AuthSession.revoked_at.is_not(None)),
        )
    )


async def session_is_live(
    db: AsyncSession, session_id: UUID, customer_id: UUID, now: datetime
) -> bool:
    found = await db.scalar(
        select(AuthSession.id).where(
            AuthSession.id == session_id,
            AuthSession.customer_id == customer_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
    )
    return found is not None


async def rotate_refresh(
    db: AsyncSession,
    old_hash: str,
    new_hash: str,
    now: datetime,
    expires_at: datetime,
    ip_address: str | None = None,
) -> tuple[UUID, UUID] | None:
    """Swap the refresh hash atomically; only one of two concurrent callers wins. Returns
    (session_id, customer_id) for the winner, None when the token is unknown, spent, revoked
    or expired."""
    result = await db.execute(
        update(AuthSession)
        .where(
            AuthSession.refresh_hash == old_hash,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
        .values(
            refresh_hash=new_hash,
            prev_refresh_hash=old_hash,
            rotated_at=now,
            expires_at=expires_at,
            last_used_at=now,
            ip_address=func.coalesce(ip_address, AuthSession.ip_address),
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
        .returning(AuthSession.id, AuthSession.customer_id)
    )
    row = result.first()
    return (row.id, row.customer_id) if row else None


async def list_live_sessions(
    db: AsyncSession, customer_id: UUID, now: datetime, limit: int = 50
) -> list[AuthSession]:
    result = await db.execute(
        select(AuthSession)
        .where(
            AuthSession.customer_id == customer_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
        .order_by(func.coalesce(AuthSession.last_used_at, AuthSession.created_at).desc())
        .limit(limit)
    )
    return list(result.scalars())


async def get_session_by_prev_hash(db: AsyncSession, prev_hash: str) -> AuthSession | None:
    result = await db.execute(select(AuthSession).where(AuthSession.prev_refresh_hash == prev_hash))
    return result.scalar_one_or_none()


async def revoke_sessions(
    db: AsyncSession,
    customer_id: UUID,
    now: datetime,
    reason: str,
    *,
    only: UUID | None = None,
    keep: UUID | None = None,
) -> None:
    query = update(AuthSession).where(
        AuthSession.customer_id == customer_id, AuthSession.revoked_at.is_(None)
    )
    if only is not None:
        query = query.where(AuthSession.id == only)
    if keep is not None:
        query = query.where(AuthSession.id != keep)
    await db.execute(query.values(revoked_at=now, revoked_reason=reason))


# -- emailed tokens ------------------------------------------------------------------------


async def create_token(
    db: AsyncSession,
    customer_id: UUID,
    purpose: str,
    token_hash: str,
    email: str,
    now: datetime,
    expires_at: datetime,
) -> AuthToken:
    row = AuthToken(
        customer_id=customer_id,
        purpose=purpose,
        token_hash=token_hash,
        email=email,
        expires_at=expires_at,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    await db.flush()
    return row


async def void_tokens(db: AsyncSession, customer_id: UUID, purpose: str, now: datetime) -> None:
    await db.execute(
        update(AuthToken)
        .where(
            AuthToken.customer_id == customer_id,
            AuthToken.purpose == purpose,
            AuthToken.used_at.is_(None),
        )
        .values(used_at=now)
    )


async def token_issued_since(
    db: AsyncSession, customer_id: UUID, purpose: str, since: datetime
) -> bool:
    found = await db.scalar(
        select(AuthToken.id)
        .where(
            AuthToken.customer_id == customer_id,
            AuthToken.purpose == purpose,
            AuthToken.created_at > since,
        )
        .limit(1)
    )
    return found is not None


async def consume_token(
    db: AsyncSession, token_hash: str, purpose: str, now: datetime
) -> AuthToken | None:
    """Spend a token exactly once: the UPDATE only matches an unused, unexpired row."""
    result = await db.execute(
        update(AuthToken)
        .where(
            AuthToken.token_hash == token_hash,
            AuthToken.purpose == purpose,
            AuthToken.used_at.is_(None),
            AuthToken.expires_at > now,
        )
        .values(used_at=now)
        .execution_options(synchronize_session=False)
        .returning(AuthToken.id)
    )
    token_id = result.scalar_one_or_none()
    return await db.get(AuthToken, token_id) if token_id else None


async def get_agent_token(db: AsyncSession, customer_id: UUID, token_id: UUID) -> AgentToken | None:
    result = await db.execute(
        select(AgentToken).where(AgentToken.id == token_id, AgentToken.customer_id == customer_id)
    )
    return result.scalar_one_or_none()


async def get_agent_token_by_hash(db: AsyncSession, token_hash: str) -> AgentToken | None:
    result = await db.execute(select(AgentToken).where(AgentToken.token_hash == token_hash))
    return result.scalar_one_or_none()


async def list_agent_tokens(db: AsyncSession, customer_id: UUID) -> list[AgentToken]:
    result = await db.execute(
        select(AgentToken)
        .where(AgentToken.customer_id == customer_id)
        .order_by(AgentToken.created_at.desc())
    )
    return list(result.scalars().all())


async def revoke_agent_token(
    db: AsyncSession, customer_id: UUID, token_id: UUID, now: datetime
) -> bool:
    result = await db.execute(
        update(AgentToken)
        .where(
            AgentToken.id == token_id,
            AgentToken.customer_id == customer_id,
            AgentToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount > 0
