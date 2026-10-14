"""Billing data access. Writes flush, never commit (services own transactions)."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from domains.billing.models import (
    CreditNote,
    DocumentCounter,
    Invoice,
    ProviderCustomer,
    SavedCard,
    SavedCardStatus,
)


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    for instance in instances:
        await db.refresh(instance)


# -- provider customers ----------------------------------------------------------


async def get_provider_customer(
    db: AsyncSession, provider: str, customer_id: UUID
) -> ProviderCustomer | None:
    result = await db.execute(
        select(ProviderCustomer).where(
            ProviderCustomer.provider == provider, ProviderCustomer.customer_id == customer_id
        )
    )
    return result.scalar_one_or_none()


# -- saved cards -----------------------------------------------------------------


async def get_saved_card(db: AsyncSession, customer_id: UUID, card_id: UUID) -> SavedCard | None:
    result = await db.execute(
        select(SavedCard).where(SavedCard.id == card_id, SavedCard.customer_id == customer_id)
    )
    return result.scalar_one_or_none()


async def get_saved_card_by_method(
    db: AsyncSession, provider: str, payment_method_id: str
) -> SavedCard | None:
    result = await db.execute(
        select(SavedCard).where(
            SavedCard.provider == provider,
            SavedCard.provider_payment_method_id == payment_method_id,
        )
    )
    return result.scalar_one_or_none()


async def list_active_cards(
    db: AsyncSession, customer_id: UUID, limit: int, offset: int
) -> tuple[list[SavedCard], int]:
    where = (SavedCard.customer_id == customer_id, SavedCard.status == SavedCardStatus.ACTIVE)
    total = await db.scalar(select(func.count()).select_from(SavedCard).where(*where)) or 0
    rows = await db.execute(
        select(SavedCard)
        .where(*where)
        .order_by(SavedCard.created_at.desc(), SavedCard.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows.scalars()), total


# -- documents ---------------------------------------------------------------------


async def next_document_number(db: AsyncSession, kind: str, year: int) -> int:
    """Gapless counter. The UPDATE row-locks until the issuing transaction ends,
    so concurrent issuers serialize and a rollback releases the number."""
    exists = await db.scalar(
        select(DocumentCounter.id).where(DocumentCounter.kind == kind, DocumentCounter.year == year)
    )
    if exists is None:
        try:
            async with db.begin_nested():
                db.add(DocumentCounter(kind=kind, year=year, last_value=0))
        except IntegrityError:
            pass  # a concurrent issuer created it first
    result = await db.execute(
        update(DocumentCounter)
        .where(DocumentCounter.kind == kind, DocumentCounter.year == year)
        .values(last_value=DocumentCounter.last_value + 1)
        .returning(DocumentCounter.last_value)
    )
    return result.scalar_one()


def format_number(prefix: str, year: int, value: int) -> str:
    return f"{prefix}-{year}-{value:06d}"


def current_year() -> int:
    return datetime.now(UTC).year


async def get_invoice_for_order(db: AsyncSession, order_id: UUID) -> Invoice | None:
    result = await db.execute(
        select(Invoice).options(selectinload(Invoice.lines)).where(Invoice.order_id == order_id)
    )
    return result.scalar_one_or_none()


async def get_invoice(
    db: AsyncSession, invoice_id: UUID, customer_id: UUID | None = None
) -> Invoice | None:
    stmt = select(Invoice).options(selectinload(Invoice.lines)).where(Invoice.id == invoice_id)
    if customer_id is not None:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_invoices(
    db: AsyncSession, limit: int, offset: int, customer_id: UUID | None = None
) -> tuple[list[Invoice], int]:
    where = (Invoice.customer_id == customer_id,) if customer_id is not None else ()
    total = await db.scalar(select(func.count()).select_from(Invoice).where(*where)) or 0
    rows = await db.execute(
        select(Invoice)
        .options(selectinload(Invoice.lines))
        .where(*where)
        .order_by(Invoice.issued_at.desc(), Invoice.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows.scalars()), total


async def get_credit_note_for_txn(db: AsyncSession, txn_id: UUID) -> CreditNote | None:
    result = await db.execute(select(CreditNote).where(CreditNote.payment_transaction_id == txn_id))
    return result.scalar_one_or_none()


async def credit_note_totals(db: AsyncSession, invoice_id: UUID) -> tuple[int, int]:
    """(sum of amount_minor, sum of tax_minor) already credited against an invoice."""
    row = (
        await db.execute(
            select(
                func.coalesce(func.sum(CreditNote.amount_minor), 0),
                func.coalesce(func.sum(CreditNote.tax_minor), 0),
            ).where(CreditNote.invoice_id == invoice_id)
        )
    ).one()
    return int(row[0]), int(row[1])


async def list_credit_notes(
    db: AsyncSession, limit: int, offset: int, invoice_id: UUID | None = None
) -> tuple[list[CreditNote], int]:
    where = (CreditNote.invoice_id == invoice_id,) if invoice_id is not None else ()
    total = await db.scalar(select(func.count()).select_from(CreditNote).where(*where)) or 0
    rows = await db.execute(
        select(CreditNote)
        .where(*where)
        .order_by(CreditNote.issued_at.desc(), CreditNote.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows.scalars()), total
