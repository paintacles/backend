"""Customer data access. ORM only; address reads always carry the owner."""

from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from domains.customers.models import Address, Customer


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
