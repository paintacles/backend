"""Data export and account deletion.

Export. One JSON document with everything we hold about the customer: profile (phone
decrypted), addresses, orders as they see them, payments, refund requests, invoices, saved cards
(last four digits only, never a card number) and the times staff looked at their phone number.
It needs the password again, and the owner is emailed that it happened.

Deletion. Orders, payments and invoices must keep their owner (tax and accounting), so the
customer row is never removed; it is anonymised: contact details, password, addresses, saved
cards, carts, wishlist, review windows, sessions and tokens are gone, reviews keep their words but not their author ("Verified buyer"), the shipping address on each order keeps only its
country, and the email is replaced by an unusable placeholder (so it can register again). A
customer with orders still being produced, or delivered within the last 30 days (the defect
window), cannot delete yet; unpaid orders are cancelled first.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from domains.account.errors import OpenOrdersError
from domains.billing.models import Invoice, SavedCard, SavedCardStatus
from domains.customers import account_service, repository
from domains.customers.errors import InvalidCredentialsError
from domains.customers.models import (
    Address,
    AgentToken,
    AuthSession,
    AuthToken,
    Customer,
    CustomerAccessLog,
)
from domains.fulfillment import repository as fulfillment_repo
from domains.notify import service as notify_service
from domains.notify.models import CustomerEmailPreference
from domains.ops import service as ops_service
from domains.orders import repository as orders_repo
from domains.orders import service as orders_service
from domains.orders.models import Cart, GiftRecipientRecord, Order, OrderStatus
from domains.orders.schemas import FulfillmentSummary, customer_view
from domains.payments.models import Payment, RefundRequest, RefundRequestStatus
from domains.promotions import service as promotions_service
from domains.reviews import repository as reviews_repo
from domains.reviews.rules import ANONYMOUS_NAME
from domains.wishlist import repository as wishlist_repo
from workers import dispatch

DEFECT_WINDOW = timedelta(days=30)
EXPORT_ORDER_LIMIT = 10_000


async def _customer(db: AsyncSession, customer_id: UUID) -> Customer:
    """Retrieve an active customer record by ID or raise InvalidCredentialsError.

    :param db: Active asynchronous database session.
    :param customer_id: Customer UUID.
    :return: Customer model instance.
    """
    customer = await repository.get_customer(db, customer_id)
    if customer is None or customer.deleted_at is not None:
        raise InvalidCredentialsError()
    return customer


def _iso(moment: datetime | None) -> str | None:
    """Format an optional datetime object to ISO-8601 string representation.

    :param moment: Datetime instance or None.
    :return: ISO-formatted string or None.
    """
    return moment.isoformat() if moment else None


# -- export ---------------------------------------------------------------------------------


async def export_data(db: AsyncSession, customer_id: UUID, password: str) -> dict:
    """Compile and export all held customer account data as a structured dictionary.

    :param db: Active asynchronous database session.
    :param customer_id: Customer UUID.
    :param password: Customer password for confirmation.
    :return: Dictionary containing complete customer data export.
    """
    customer = await _customer(db, customer_id)
    await account_service.check_password(db, customer, password)

    addresses = (
        (
            await db.execute(
                select(Address)
                .where(Address.customer_id == customer.id)
                .order_by(Address.created_at, Address.id)
            )
        )
        .scalars()
        .all()
    )
    orders, _ = await orders_repo.list_orders(db, customer.id, EXPORT_ORDER_LIMIT, 0)
    shipments = await fulfillment_repo.list_for_orders(db, [o.id for o in orders])
    summaries = {
        oid: FulfillmentSummary(
            status=f.status.value,
            carrier=f.carrier,
            tracking_number=f.tracking_number,
            tracking_url=f.tracking_url,
        )
        for oid, f in shipments.items()
    }
    order_ids = [o.id for o in orders]
    numbers = {o.id: o.order_number for o in orders}
    payments = (
        (await db.execute(select(Payment).where(Payment.order_id.in_(order_ids)))).scalars().all()
        if order_ids
        else []
    )
    refunds = (
        (
            await db.execute(
                select(RefundRequest).where(RefundRequest.payment_id.in_([p.id for p in payments]))
            )
        )
        .scalars()
        .all()
        if payments
        else []
    )
    invoices = (
        (await db.execute(select(Invoice).where(Invoice.customer_id == customer.id)))
        .scalars()
        .all()
    )
    cards = (
        (
            await db.execute(
                select(SavedCard).where(
                    SavedCard.customer_id == customer.id,
                    SavedCard.status == SavedCardStatus.ACTIVE,
                )
            )
        )
        .scalars()
        .all()
    )
    looked = (
        (
            await db.execute(
                select(CustomerAccessLog)
                .where(CustomerAccessLog.customer_id == customer.id)
                .order_by(CustomerAccessLog.created_at)
            )
        )
        .scalars()
        .all()
    )
    payment_order = {p.id: numbers.get(p.order_id) for p in payments}
    devices = await account_service.list_sessions(db, customer.id)
    email_preferences = await notify_service.customer_preferences(db, customer.id)

    document = {
        "exported_at": datetime.now(UTC).isoformat(),
        "profile": {
            "id": str(customer.id),
            "email": customer.email,
            "email_verified_at": _iso(customer.email_verified_at),
            "first_name": customer.first_name,
            "last_name": customer.last_name,
            "phone": customer.phone,
            "preferred_currency": customer.preferred_currency,
            "marketing_emails": customer.marketing_emails,
            "marketing_consent_at": _iso(customer.marketing_consent_at),
            "birthday_month": customer.birthday_month,
            "created_at": _iso(customer.created_at),
        },
        "email_preferences": email_preferences,
        "addresses": [
            {
                "label": a.label,
                "first_name": a.first_name,
                "last_name": a.last_name,
                "line1": a.line1,
                "line2": a.line2,
                "city": a.city,
                "province": a.province,
                "postal_code": a.postal_code,
                "country": a.country,
                "phone": a.phone,
                "is_default": a.is_default,
            }
            for a in addresses
        ],
        "orders": [customer_view(o, summaries.get(o.id)).model_dump(mode="json") for o in orders],
        "payments": [
            {
                "order_number": numbers.get(p.order_id),
                "amount_minor": p.amount_minor,
                "currency": p.currency,
                "status": p.status.value,
                "created_at": _iso(p.created_at),
            }
            for p in payments
        ],
        "refund_requests": [
            {
                "order_number": payment_order.get(r.payment_id),
                "amount_minor": r.amount_minor,
                "reason": r.reason,
                "status": r.status.value,
                "created_at": _iso(r.created_at),
                "decided_at": _iso(r.decided_at),
            }
            for r in refunds
        ],
        "invoices": [
            {
                "number": i.number,
                "currency": i.currency,
                "total_minor": i.total_minor,
                "status": i.status.value,
                "issued_at": _iso(i.issued_at),
            }
            for i in invoices
        ],
        "saved_cards": [
            {"last4": c.last4, "expiry_month": c.expiry_month, "expiry_year": c.expiry_year}
            for c in cards
        ],
        "wishlist": [
            {
                "product": product.title,
                "variant": variant.title,
                "sku": variant.sku,
                "saved_at": _iso(item.created_at),
            }
            for item, variant, product in await wishlist_repo.list_page(db, customer.id, 1_000, 0)
        ],
        "reviews": [
            {
                "product": product.title,
                "rating": review.rating,
                "title": review.title,
                "body": review.body,
                "status": review.status.value,
                "source": review.source.value,
                "shown_as": review.author_name,
                "submitted_at": _iso(review.submitted_at),
                "store_reply": review.store_reply,
            }
            for review, product in await reviews_repo.for_customer_export(db, customer.id)
        ],
        "coupons": [
            coupon.model_dump(mode="json", exclude={"id"})
            for coupon in (await promotions_service.wallet(db, customer.id, None, 10_000, 0))[0]
        ],
        "signed_in_devices": [
            {
                "device": d.device,
                "ip_address": d.ip_address,
                "signed_in_at": _iso(d.created_at),
                "last_used_at": _iso(d.last_used_at),
            }
            for d in devices
        ],
        "staff_access_to_personal_data": [
            {"field": entry.field, "at": _iso(entry.created_at)} for entry in looked
        ],
    }
    await dispatch.enqueue_account_email(
        db,
        kind="data_exported",
        dedupe=f"export:{customer.id}:{datetime.now(UTC).timestamp()}",
        to_email=customer.email,
        to_name=customer.first_name or "",
    )
    return document


# -- deletion -------------------------------------------------------------------------------


async def _blocking_orders(db: AsyncSession, customer_id: UUID) -> list[str]:
    """Find in-flight or defect-window order numbers preventing account deletion.

    :param db: Active asynchronous database session.
    :param customer_id: Customer UUID.
    :return: Sorted list of blocking order numbers.
    """
    cutoff = datetime.now(UTC) - DEFECT_WINDOW
    rows = (await db.execute(select(Order).where(Order.customer_id == customer_id))).scalars().all()
    blocking: list[str] = []
    for order in rows:
        updated = (
            order.updated_at if order.updated_at.tzinfo else order.updated_at.replace(tzinfo=UTC)
        )
        if order.status in (OrderStatus.PAID, OrderStatus.ROUTED) or (
            order.status == OrderStatus.FULFILLED and updated > cutoff
        ):
            blocking.append(order.order_number)
    open_requests = (
        (
            await db.execute(
                select(Order.order_number)
                .join(Payment, Payment.order_id == Order.id)
                .join(RefundRequest, RefundRequest.payment_id == Payment.id)
                .where(
                    Order.customer_id == customer_id,
                    RefundRequest.status == RefundRequestStatus.REQUESTED,
                )
            )
        )
        .scalars()
        .all()
    )
    return sorted({*blocking, *open_requests})


async def delete_account(db: AsyncSession, customer_id: UUID, password: str) -> None:
    """Anonymize and delete a customer account and associated personal data.

    :param db: Active asynchronous database session.
    :param customer_id: Customer UUID.
    :param password: Customer password for confirmation.
    """
    customer = await _customer(db, customer_id)
    await account_service.check_password(db, customer, password)
    blocking = await _blocking_orders(db, customer.id)
    if blocking:
        raise OpenOrdersError(blocking)

    # Unpaid orders go first: nothing was charged, and they would otherwise linger.
    pending = (
        (
            await db.execute(
                select(Order.id).where(
                    Order.customer_id == customer.id,
                    Order.status == OrderStatus.PENDING_PAYMENT,
                )
            )
        )
        .scalars()
        .all()
    )
    for order_id in pending:
        await orders_service.cancel(db, customer.id, order_id, f"customer:{customer.id}")

    old_email, name = customer.email, customer.first_name or ""
    now = datetime.now(UTC)

    orders = (
        (await db.execute(select(Order).where(Order.customer_id == customer.id))).scalars().all()
    )
    for order in orders:  # keep where it went (country), not who or where exactly
        address = order.shipping_address or {}
        order.shipping_address = {
            "country": address.get("country"),
            "province": address.get("province"),
            "deleted": True,
        }
        # A gift names someone else: what was written to them, their name and their address go
        # too. No open order is left here (see _blocking_orders), so nobody still needs them.
        order.gift_message = None
        order.gift_recipient_name = None
        order.gift_recipient_email = None
    if orders:
        # Including the audit record the cancel above may just have written.
        await db.execute(
            delete(GiftRecipientRecord).where(
                GiftRecipientRecord.order_id.in_([order.id for order in orders])
            )
        )
    for card in (
        (await db.execute(select(SavedCard).where(SavedCard.customer_id == customer.id)))
        .scalars()
        .all()
    ):
        card.status = SavedCardStatus.DELETED
        card.deleted_at = card.deleted_at or now
        card.provider_payment_method_id = f"deleted:{card.id}"  # the token is not kept
    for cart in (
        (await db.execute(select(Cart).where(Cart.customer_id == customer.id))).scalars().all()
    ):
        await db.delete(cart)
    await db.execute(delete(Address).where(Address.customer_id == customer.id))
    await db.execute(delete(AuthSession).where(AuthSession.customer_id == customer.id))
    await db.execute(delete(AuthToken).where(AuthToken.customer_id == customer.id))
    await db.execute(
        update(AgentToken)
        .where(AgentToken.customer_id == customer.id, AgentToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await db.execute(
        delete(CustomerEmailPreference).where(CustomerEmailPreference.customer_id == customer.id)
    )
    await wishlist_repo.delete_for_customer(db, customer.id)
    # Reviews are kept with their words (they were written about a product, not about the
    # person) but lose their author: the name shown becomes "Verified buyer". Their status and
    # the product's rating are untouched. Review windows are not needed any more.
    await reviews_repo.anonymise_for_customer(db, customer.id, ANONYMOUS_NAME, now)
    await reviews_repo.delete_requests_for_customer(db, customer.id)
    await ops_service.forget_recipient(db, old_email)

    customer.email = f"deleted-{customer.id.hex}@deleted.invalid"
    customer.password_hash = "!"  # matches no password
    customer.birthday_month = None
    customer.birthday_set_at = None
    customer.first_name = None
    customer.last_name = None
    customer.phone = "-"
    customer.email_verified_at = None
    customer.marketing_emails = False
    customer.marketing_consent_at = None
    customer.failed_login_count = 0
    customer.failed_login_at = None
    customer.locked_until = None
    customer.deleted_at = now
    await repository.save(db, customer)

    # Written last so it is the one message that keeps the old address until it is sent.
    await dispatch.enqueue_account_email(
        db,
        kind="deleted",
        dedupe=f"deleted:{customer.id}",
        to_email=old_email,
        to_name=name,
    )
