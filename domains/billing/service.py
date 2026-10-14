"""Billing logic: provider customers, saved cards, invoices, credit notes.

Provider-agnostic: nothing here imports a PSP. Money is integer minor units
and every document is derived from the order snapshot (never from client
input). Invoices and credit notes are issued inside the transaction that
confirms the payment or settles the refund, so a document exists exactly when
the money event does. Mistakes are corrected with a credit note or a void,
never a delete.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.logging import get_logger
from domains.billing import repository
from domains.billing.errors import (
    CardNotFoundError,
    CreditNoteInvariantError,
    InvoiceMismatchError,
    InvoiceNotFoundError,
)
from domains.billing.models import (
    CreditNote,
    Invoice,
    InvoiceLine,
    ProviderCustomer,
    SavedCard,
    SavedCardStatus,
)
from domains.customers import repository as customers_repo
from domains.orders.errors import OrderNotFoundError
from domains.orders.models import Order
from domains.payments.models import Payment, PaymentTransaction
from shared.money import format_money

log = get_logger("paintacles.billing")


# -- provider customers ----------------------------------------------------------


async def get_provider_customer_id(
    db: AsyncSession, customer_id: UUID, provider: str
) -> str | None:
    row = await repository.get_provider_customer(db, provider, customer_id)
    return row.provider_customer_id if row else None


async def ensure_provider_customer(
    db: AsyncSession, customer_id: UUID, provider: str, provider_customer_id: str
) -> ProviderCustomer:
    """Idempotent mapping insert. A conflicting existing mapping is a bug: refuse loudly."""
    existing = await repository.get_provider_customer(db, provider, customer_id)
    if existing is not None:
        if existing.provider_customer_id != provider_customer_id:
            raise ValueError("provider customer mapping conflict")
        return existing
    row = ProviderCustomer(
        customer_id=customer_id, provider=provider, provider_customer_id=provider_customer_id
    )
    await repository.save(db, row)
    return row


# -- saved cards -----------------------------------------------------------------


def _expired(card: SavedCard, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    return (card.expiry_year, card.expiry_month) < (now.year, now.month)


async def save_card(
    db: AsyncSession,
    customer_id: UUID,
    provider: str,
    payment_method_id: str,
    last4: str,
    expiry_month: int,
    expiry_year: int,
) -> SavedCard:
    """Store a provider token plus display fields. Never card numbers."""
    by_method = await repository.get_saved_card_by_method(db, provider, payment_method_id)
    if by_method is not None:
        if by_method.customer_id != customer_id:
            raise ValueError("payment method belongs to another customer")
        return by_method
    cards, _ = await repository.list_active_cards(db, customer_id, 100, 0)
    for card in cards:  # same physical card saved twice: keep the first token
        if (card.last4, card.expiry_month, card.expiry_year) == (last4, expiry_month, expiry_year):
            return card
    card = SavedCard(
        customer_id=customer_id,
        provider=provider,
        provider_payment_method_id=payment_method_id,
        last4=last4,
        expiry_month=expiry_month,
        expiry_year=expiry_year,
    )
    await repository.save(db, card)
    return card


async def get_usable_card(
    db: AsyncSession, customer_id: UUID, card_id: UUID, provider: str
) -> SavedCard:
    """Owner-scoped, active, unexpired, same provider, and tokenized under a known
    provider customer. Anything else is one indistinguishable not-found."""
    card = await repository.get_saved_card(db, customer_id, card_id)
    if (
        card is None
        or card.status != SavedCardStatus.ACTIVE
        or card.provider != provider
        or _expired(card)
        or await repository.get_provider_customer(db, provider, customer_id) is None
    ):
        raise CardNotFoundError(card_id)
    return card


async def list_cards(
    db: AsyncSession, customer_id: UUID, page: int, page_size: int
) -> tuple[list[SavedCard], int]:
    return await repository.list_active_cards(db, customer_id, page_size, (page - 1) * page_size)


async def delete_card(db: AsyncSession, customer_id: UUID, card_id: UUID, actor: str) -> None:
    """Local soft delete (the PSP has no delete endpoint). Idempotent; foreign ids 404."""
    card = await repository.get_saved_card(db, customer_id, card_id)
    if card is None:
        raise CardNotFoundError(card_id)
    if card.status == SavedCardStatus.DELETED:
        return
    card.status = SavedCardStatus.DELETED
    card.deleted_at = datetime.now(UTC)
    await repository.save(db, card)
    log.info("saved card deleted card=%s actor=%s", card.id, actor)


# -- invoices ----------------------------------------------------------------------


async def _customer_contact(db: AsyncSession, customer_id: UUID) -> tuple[str, str] | None:
    customer = await customers_repo.get_customer(db, customer_id)
    if customer is None:
        return None
    return customer.email, customer.first_name or "there"


async def issue_invoice(db: AsyncSession, order_id: UUID, actor: str) -> Invoice:
    """Idempotent on order_id. Raises InvoiceMismatchError (rolling back the caller's
    confirm) if the order snapshot does not balance: money with no valid invoice is
    not allowed to settle silently."""
    existing = await repository.get_invoice_for_order(db, order_id)
    if existing is not None:
        return existing
    result = await db.execute(
        select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    )
    order = result.scalar_one_or_none()
    if order is None:
        raise OrderNotFoundError(order_id)
    bd = order.price_breakdown or {}
    try:
        subtotal, discount = int(bd["subtotal_minor"]), int(bd["discount_minor"])
        shipping, tax = int(bd["shipping_minor"]), int(bd["tax_minor"])
        tax_rule, shipping_rule = str(bd["tax_rule"]), str(bd["shipping_rule"])
    except KeyError, TypeError, ValueError:
        raise InvoiceMismatchError(order_id, "price breakdown incomplete") from None

    lines = [
        InvoiceLine(
            position=i,
            sku=item.sku,
            title=item.title,
            quantity=item.quantity,
            unit_minor=item.unit_minor,
            line_total_minor=item.quantity * item.unit_minor,
        )
        for i, item in enumerate(order.items, start=1)
    ]
    if not lines:
        raise InvoiceMismatchError(order_id, "order has no lines")
    if sum(line.line_total_minor for line in lines) != subtotal:
        raise InvoiceMismatchError(order_id, "line totals differ from subtotal")
    if subtotal - discount + shipping + tax != order.total_minor:
        raise InvoiceMismatchError(order_id, "components differ from order total")

    year = repository.current_year()
    number = repository.format_number(
        "INV", year, await repository.next_document_number(db, "invoice", year)
    )
    invoice = Invoice(
        number=number,
        order_id=order.id,
        customer_id=order.customer_id,
        currency=order.currency,
        subtotal_minor=subtotal,
        discount_minor=discount,
        shipping_minor=shipping,
        tax_minor=tax,
        total_minor=order.total_minor,
        tax_rule=tax_rule[:64],
        shipping_rule=shipping_rule[:64],
        lines=lines,
    )
    await repository.save(db, invoice)
    await db.refresh(invoice, attribute_names=["lines"])

    contact = await _customer_contact(db, order.customer_id)
    if contact is not None:
        from workers import dispatch

        cur = invoice.currency
        await dispatch.enqueue_receipt(
            db,
            invoice_id=invoice.id,
            to_email=contact[0],
            to_name=contact[1],
            context={
                "invoice_number": invoice.number,
                "order_number": order.order_number,
                "date": invoice.issued_at.strftime("%Y-%m-%d"),
                "subtotal": format_money(subtotal, cur),
                "discount": format_money(discount, cur),
                "discount_raw": discount,
                "shipping": format_money(shipping, cur),
                "tax": format_money(tax, cur),
                "tax_rule": invoice.tax_rule,
                "total": format_money(invoice.total_minor, cur),
                "lines": [
                    {
                        "title": line.title,
                        "qty": line.quantity,
                        "line_total": format_money(line.line_total_minor, cur),
                    }
                    for line in invoice.lines
                ],
            },
        )
    log.info("invoice issued number=%s order=%s actor=%s", invoice.number, order.id, actor)
    return invoice


async def get_invoice(
    db: AsyncSession, invoice_id: UUID, customer_id: UUID | None = None
) -> Invoice:
    invoice = await repository.get_invoice(db, invoice_id, customer_id)
    if invoice is None:
        raise InvoiceNotFoundError(invoice_id)
    return invoice


async def get_invoice_for_order(db: AsyncSession, customer_id: UUID, order_id: UUID) -> Invoice:
    invoice = await repository.get_invoice_for_order(db, order_id)
    if invoice is None or invoice.customer_id != customer_id:
        raise InvoiceNotFoundError(order_id)
    return invoice


async def list_invoices(
    db: AsyncSession, page: int, page_size: int, customer_id: UUID | None = None
) -> tuple[list[Invoice], int]:
    return await repository.list_invoices(db, page_size, (page - 1) * page_size, customer_id)


async def list_credit_notes(
    db: AsyncSession, page: int, page_size: int
) -> tuple[list[CreditNote], int]:
    return await repository.list_credit_notes(db, page_size, (page - 1) * page_size)


# -- credit notes ----------------------------------------------------------------


async def issue_credit_note(
    db: AsyncSession, payment: Payment, txn: PaymentTransaction, actor: str
) -> CreditNote | None:
    """One credit note per succeeded refund transaction (unique), pro-rating tax.

    Returns None when the order predates billing and has no invoice (logged for
    ops to backfill). Never lets credits exceed the invoice.
    """
    existing = await repository.get_credit_note_for_txn(db, txn.id)
    if existing is not None:
        return existing
    invoice = await repository.get_invoice_for_order(db, payment.order_id)
    if invoice is None:
        log.warning("refund %s settled without an invoice (pre-billing order)", txn.id)
        return None
    prior_amount, prior_tax = await repository.credit_note_totals(db, invoice.id)
    amount = txn.amount_minor
    if invoice.total_minor <= 0 or amount <= 0:
        raise CreditNoteInvariantError(invoice.id, "non-positive amount")
    if prior_amount + amount > invoice.total_minor:
        raise CreditNoteInvariantError(invoice.id, "credits would exceed invoice total")
    if prior_amount + amount == invoice.total_minor:
        tax = invoice.tax_minor - prior_tax  # final note absorbs rounding
    else:
        # half-up pro-rata in integer math
        tax = (amount * invoice.tax_minor * 2 + invoice.total_minor) // (2 * invoice.total_minor)
        tax = min(tax, invoice.tax_minor - prior_tax)
    tax = max(0, min(tax, amount))

    year = repository.current_year()
    number = repository.format_number(
        "CN", year, await repository.next_document_number(db, "credit_note", year)
    )
    note = CreditNote(
        number=number,
        invoice_id=invoice.id,
        payment_transaction_id=txn.id,
        amount_minor=amount,
        tax_minor=tax,
        reason=txn.reason or "unspecified",
    )
    await repository.save(db, note)

    order = (await db.execute(select(Order).where(Order.id == payment.order_id))).scalar_one()
    contact = await _customer_contact(db, order.customer_id)
    if contact is not None:
        from workers import dispatch

        await dispatch.enqueue_credit_note(
            db,
            credit_note_id=note.id,
            to_email=contact[0],
            to_name=contact[1],
            context={
                "credit_note_number": note.number,
                "invoice_number": invoice.number,
                "order_number": order.order_number,
                "date": note.issued_at.strftime("%Y-%m-%d"),
                "amount": format_money(amount, invoice.currency),
                "tax": format_money(tax, invoice.currency),
            },
        )
    log.info("credit note issued number=%s invoice=%s actor=%s", note.number, invoice.id, actor)
    return note
