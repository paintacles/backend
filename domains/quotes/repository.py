"""Database repository for quotes persistence and queries."""

from uuid import UUID

from sqlalchemy import func, literal, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from domains.customers.models import Customer
from domains.quotes.models import (
    BulkQuote,
    PersonalisationQuote,
    QuoteStatus,
)
from domains.quotes.schemas import AdminQuoteListItem


async def create_personalisation(
    db: AsyncSession, quote: PersonalisationQuote
) -> PersonalisationQuote:
    db.add(quote)
    await db.flush()
    await db.refresh(quote)
    return quote


async def create_bulk(db: AsyncSession, quote: BulkQuote) -> BulkQuote:
    db.add(quote)
    await db.flush()
    await db.refresh(quote)
    return quote


async def has_pending_personalisation(
    db: AsyncSession, customer_id: UUID, variant_id: UUID
) -> bool:
    stmt = (
        select(func.count())
        .select_from(PersonalisationQuote)
        .where(
            PersonalisationQuote.customer_id == customer_id,
            PersonalisationQuote.variant_id == variant_id,
            PersonalisationQuote.status == QuoteStatus.PENDING,
        )
    )
    count = await db.scalar(stmt)
    return (count or 0) > 0


async def has_pending_bulk(db: AsyncSession, customer_id: UUID, product_id: UUID) -> bool:
    stmt = (
        select(func.count())
        .select_from(BulkQuote)
        .where(
            BulkQuote.customer_id == customer_id,
            BulkQuote.product_id == product_id,
            BulkQuote.status == QuoteStatus.PENDING,
        )
    )
    count = await db.scalar(stmt)
    return (count or 0) > 0


async def count_pending_custom_bulk(db: AsyncSession, customer_id: UUID) -> int:
    stmt = (
        select(func.count())
        .select_from(BulkQuote)
        .where(
            BulkQuote.customer_id == customer_id,
            BulkQuote.custom_design.is_(True),
            BulkQuote.status == QuoteStatus.PENDING,
        )
    )
    return (await db.scalar(stmt)) or 0


async def get_personalisation_by_id(
    db: AsyncSession, quote_id: UUID, lock: bool = False
) -> PersonalisationQuote | None:
    stmt = select(PersonalisationQuote).where(PersonalisationQuote.id == quote_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def get_bulk_by_id(db: AsyncSession, quote_id: UUID, lock: bool = False) -> BulkQuote | None:
    stmt = select(BulkQuote).where(BulkQuote.id == quote_id)
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def get_for_customer(
    db: AsyncSession, customer_id: UUID
) -> tuple[list[PersonalisationQuote], list[BulkQuote]]:
    p_stmt = (
        select(PersonalisationQuote)
        .where(PersonalisationQuote.customer_id == customer_id)
        .order_by(PersonalisationQuote.created_at.desc())
    )
    b_stmt = (
        select(BulkQuote)
        .where(BulkQuote.customer_id == customer_id)
        .order_by(BulkQuote.created_at.desc())
    )
    p_rows = (await db.execute(p_stmt)).scalars().all()
    b_rows = (await db.execute(b_stmt)).scalars().all()
    return list(p_rows), list(b_rows)


def _customer_display_name(first_name: str | None, last_name: str | None, email: str) -> str:
    name_parts = [p for p in (first_name, last_name) if p]
    return " ".join(name_parts) if name_parts else email


def _p_to_item(pq: PersonalisationQuote, cust: Customer) -> AdminQuoteListItem:
    return AdminQuoteListItem(
        id=pq.id,
        quote_type="personalisation",
        status=pq.status,
        customer_id=pq.customer_id,
        customer_email=cust.email,
        customer_name=_customer_display_name(cust.first_name, cust.last_name, cust.email),
        details={
            "category": pq.category.value,
            "note": pq.note,
            "product_title": pq.product_title,
            "variant_title": pq.variant_title,
            "sku": pq.sku,
            "price_minor": pq.price_minor,
            "currency": pq.currency,
            "attributes": pq.attributes,
        },
        admin_notes=pq.admin_notes,
        decline_reason=pq.decline_reason,
        customer_message=pq.customer_message,
        handled_by=pq.handled_by,
        handled_at=pq.handled_at,
        created_at=pq.created_at,
        updated_at=pq.updated_at,
    )


def _b_to_item(bq: BulkQuote, cust: Customer) -> AdminQuoteListItem:
    return AdminQuoteListItem(
        id=bq.id,
        quote_type="bulk",
        status=bq.status,
        customer_id=bq.customer_id,
        customer_email=cust.email,
        customer_name=_customer_display_name(cust.first_name, cust.last_name, cust.email),
        details={
            "product_id": str(bq.product_id) if bq.product_id else None,
            "product_title": bq.product_title,
            "product_slug": bq.product_slug,
            "custom_design": bq.custom_design,
            "product_kind": bq.custom_kind,
            "base_price_minor": bq.base_price_minor,
            "currency": bq.currency,
            "quantity": bq.quantity,
            "target_delivery_date": str(bq.target_delivery_date)
            if bq.target_delivery_date
            else None,
            "destination_country": bq.destination_country,
            "breakdown_notes": bq.breakdown_notes,
        },
        admin_notes=bq.admin_notes,
        decline_reason=bq.decline_reason,
        customer_message=bq.customer_message,
        handled_by=bq.handled_by,
        handled_at=bq.handled_at,
        created_at=bq.created_at,
        updated_at=bq.updated_at,
    )


async def list_admin_quotes(
    db: AsyncSession,
    quote_type: str = "all",
    status: QuoteStatus | None = QuoteStatus.PENDING,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[AdminQuoteListItem], int]:
    """Return paginated quotes unified across personalisation and bulk."""
    offset = (page - 1) * page_size
    total_count = 0

    if quote_type in ("all", "personalisation"):
        p_count_stmt = select(func.count()).select_from(PersonalisationQuote)
        if status:
            p_count_stmt = p_count_stmt.where(PersonalisationQuote.status == status)
        p_count = await db.scalar(p_count_stmt) or 0
        total_count += p_count

        if quote_type == "personalisation":
            p_query = (
                select(PersonalisationQuote, Customer)
                .join(Customer, Customer.id == PersonalisationQuote.customer_id)
                .order_by(
                    PersonalisationQuote.created_at.asc()
                    if status == QuoteStatus.PENDING
                    else PersonalisationQuote.created_at.desc()
                )
                .offset(offset)
                .limit(page_size)
            )
            if status:
                p_query = p_query.where(PersonalisationQuote.status == status)
            rows = (await db.execute(p_query)).all()
            p_items = [_p_to_item(pq, cust) for pq, cust in rows]
            return p_items, total_count

    if quote_type in ("all", "bulk"):
        b_count_stmt = select(func.count()).select_from(BulkQuote)
        if status:
            b_count_stmt = b_count_stmt.where(BulkQuote.status == status)
        b_count = await db.scalar(b_count_stmt) or 0
        total_count += b_count

        if quote_type == "bulk":
            b_query = (
                select(BulkQuote, Customer)
                .join(Customer, Customer.id == BulkQuote.customer_id)
                .order_by(
                    BulkQuote.created_at.asc()
                    if status == QuoteStatus.PENDING
                    else BulkQuote.created_at.desc()
                )
                .offset(offset)
                .limit(page_size)
            )
            if status:
                b_query = b_query.where(BulkQuote.status == status)
            rows = (await db.execute(b_query)).all()
            b_items = [_b_to_item(bq, cust) for bq, cust in rows]
            return b_items, total_count

    # If "all", paginate IDs at the database level with UNION ALL
    p_ids = select(
        PersonalisationQuote.id.label("id"),
        literal("personalisation").label("quote_type"),
        PersonalisationQuote.created_at.label("created_at"),
    )
    if status:
        p_ids = p_ids.where(PersonalisationQuote.status == status)

    b_ids = select(
        BulkQuote.id.label("id"),
        literal("bulk").label("quote_type"),
        BulkQuote.created_at.label("created_at"),
    )
    if status:
        b_ids = b_ids.where(BulkQuote.status == status)

    u = union_all(p_ids, b_ids).subquery()
    u_stmt = (
        select(u.c.id, u.c.quote_type)
        .order_by(u.c.created_at.asc() if status == QuoteStatus.PENDING else u.c.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )
    page_rows = (await db.execute(u_stmt)).all()
    if not page_rows:
        return [], total_count

    p_ids_in_page = [r[0] for r in page_rows if r[1] == "personalisation"]
    b_ids_in_page = [r[0] for r in page_rows if r[1] == "bulk"]

    p_map: dict[UUID, AdminQuoteListItem] = {}
    if p_ids_in_page:
        p_fetch = (
            select(PersonalisationQuote, Customer)
            .join(Customer, Customer.id == PersonalisationQuote.customer_id)
            .where(PersonalisationQuote.id.in_(p_ids_in_page))
        )
        for pq, cust in (await db.execute(p_fetch)).all():
            p_map[pq.id] = _p_to_item(pq, cust)

    b_map: dict[UUID, AdminQuoteListItem] = {}
    if b_ids_in_page:
        b_fetch = (
            select(BulkQuote, Customer)
            .join(Customer, Customer.id == BulkQuote.customer_id)
            .where(BulkQuote.id.in_(b_ids_in_page))
        )
        for bq, cust in (await db.execute(b_fetch)).all():
            b_map[bq.id] = _b_to_item(bq, cust)

    items: list[AdminQuoteListItem] = []
    for qid, qtype in page_rows:
        if qtype == "personalisation" and qid in p_map:
            items.append(p_map[qid])
        elif qtype == "bulk" and qid in b_map:
            items.append(b_map[qid])

    return items, total_count
