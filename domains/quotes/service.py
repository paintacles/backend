"""Service layer for assisted-sales quotes orchestration.

Enforces business invariants, freezes catalog snapshots, coordinates atomic
transactional outbox dispatches, and logs administrative audit events.
"""

import uuid
from datetime import UTC, datetime, timedelta
from math import ceil

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domains.admin import audit
from domains.admin.models import Admin
from domains.catalog import category_service
from domains.catalog.models import Product, ProductStatus, Variant
from domains.customers.models import Customer
from domains.quotes import repository
from domains.quotes.errors import (
    DeclineReasonRequiredError,
    DeliveryDateTooSoonError,
    DuplicatePendingQuoteError,
    InactiveCatalogItemError,
    InvalidQuoteTransitionError,
    ProductNotFoundError,
    QuantityBelowMinimumError,
    QuoteNotFoundError,
    TooManyCustomRequestsError,
    VariantNotFoundError,
)
from domains.quotes.models import (
    BulkQuote,
    PersonalisationQuote,
    QuoteStatus,
)
from domains.quotes.schemas import (
    AdminQuotePageResponse,
    BulkQuoteCreateRequest,
    BulkQuoteResponse,
    CustomerQuotesListResponse,
    FrozenProductSnapshot,
    FrozenVariantSnapshot,
    PersonalisationQuoteCreateRequest,
    PersonalisationQuoteResponse,
    QuoteAdminUpdateRequest,
)
from workers import dispatch

# A customer may have this many custom design requests waiting at once.
CUSTOM_OPEN_LIMIT = 3
CUSTOM_TITLE = "Custom design"
CUSTOM_SLUG = "custom-design"


async def create_personalisation_quote(
    db: AsyncSession, customer_id: uuid.UUID, data: PersonalisationQuoteCreateRequest
) -> PersonalisationQuoteResponse:
    """Validate customer intent, freeze variant snapshot, and atomically enqueue alerts."""
    # 1. Guard against duplicate pending quote for the same customer + variant
    if await repository.has_pending_personalisation(db, customer_id, data.variant_id):
        raise DuplicatePendingQuoteError(data.variant_id)

    # 2. Query catalog variant with attached product
    stmt = (
        select(Variant, Product)
        .join(Product, Product.id == Variant.product_id)
        .where(Variant.id == data.variant_id)
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise VariantNotFoundError(data.variant_id)
    variant, product = row

    if product.status != ProductStatus.ACTIVE:
        raise InactiveCatalogItemError(data.variant_id, f"product status is {product.status.value}")

    # 3. Read customer details
    customer = await db.get(Customer, customer_id)
    if customer is None:
        raise ValueError(f"customer {customer_id} not found")

    # 4. Construct quote with frozen snapshot
    quote = PersonalisationQuote(
        customer_id=customer_id,
        product_id=product.id,
        variant_id=variant.id,
        product_title=product.title,
        variant_title=variant.title,
        sku=variant.sku,
        price_minor=variant.price_minor,
        currency="USD",
        attributes=variant.attributes or {},
        category=data.category,
        note=data.note.strip(),
        status=QuoteStatus.PENDING,
    )
    try:
        quote = await repository.create_personalisation(db, quote)
    except IntegrityError as exc:
        raise DuplicatePendingQuoteError(data.variant_id) from exc

    # 5. Enqueue outbox notifications inside the same database transaction
    customer_name = (
        f"{customer.first_name or ''} {customer.last_name or ''}".strip() or customer.email
    )
    item_full_title = f"{product.title} - {variant.title}"
    quote_details = f"Category: {quote.category.value}\nText/Note: {quote.note}"

    await dispatch.enqueue_quote_received(
        db,
        quote_id=quote.id,
        quote_type="personalisation",
        item_title=item_full_title,
        details=quote_details,
        to_email=customer.email,
        to_name=customer.first_name or "",
        customer_id=customer_id,
    )

    await dispatch.enqueue_admin_quote_alert(
        db,
        quote_id=quote.id,
        quote_type="personalisation",
        item_title=item_full_title,
        customer_name=customer_name,
        customer_email=customer.email,
        details=f"{quote_details}\nVariant: {variant.title} ({variant.sku})",
    )

    return _to_personalisation_response(quote)


async def create_bulk_quote(
    db: AsyncSession, customer_id: uuid.UUID, data: BulkQuoteCreateRequest
) -> BulkQuoteResponse:
    """Validate bulk volume constraints, freeze product snapshot, and enqueue alerts."""
    # 1. Enforce minimum bulk threshold
    if data.quantity < 20:
        raise QuantityBelowMinimumError(data.quantity, 20)

    # 2. Check delivery deadline (must be >= 7 days if given)
    if data.target_delivery_date is not None:
        min_date = datetime.now(UTC).date() + timedelta(days=7)
        if data.target_delivery_date < min_date:
            raise DeliveryDateTooSoonError(str(data.target_delivery_date))

    product_id: uuid.UUID | None
    custom_kind: str | None = None
    if data.custom_design:
        # 3-4. A custom design has no product to look up and no pending request to collide with.
        # The cap keeps one customer from filling the review queue with ideas.
        if await repository.count_pending_custom_bulk(db, customer_id) >= CUSTOM_OPEN_LIMIT:
            raise TooManyCustomRequestsError(CUSTOM_OPEN_LIMIT)
        product_id, item_title, item_slug, base_price = None, CUSTOM_TITLE, CUSTOM_SLUG, 0
        # The kind is a hint. A handle that names no visible category (stale, or hidden since) is
        # dropped instead of refused: the customer's idea is still worth reading.
        if data.product_kind:
            category = await category_service.resolve_filter(db, data.product_kind)
            if category is not None and category.visible and not category.is_fallback:
                custom_kind = category.handle
                item_title = f"{CUSTOM_TITLE} ({category.name})"
    else:
        assert data.product_id is not None  # the request schema guarantees one or the other
        # 3. Guard against duplicate pending bulk request
        if await repository.has_pending_bulk(db, customer_id, data.product_id):
            raise DuplicatePendingQuoteError(data.product_id)

        # 4. Query product and determine base price
        stmt = select(Product).where(Product.id == data.product_id)
        product = (await db.execute(stmt)).scalar_one_or_none()
        if product is None:
            raise ProductNotFoundError(data.product_id)

        if product.status != ProductStatus.ACTIVE:
            raise InactiveCatalogItemError(
                data.product_id, f"product status is {product.status.value}"
            )

        # Determine base price minor from lowest active variant
        variant_prices_stmt = select(Variant.price_minor).where(Variant.product_id == product.id)
        prices = (await db.execute(variant_prices_stmt)).scalars().all()
        product_id, item_title, item_slug = product.id, product.title, product.slug
        base_price = min(prices) if prices else 0

    # 5. Read customer details
    customer = await db.get(Customer, customer_id)
    if customer is None:
        raise ValueError(f"customer {customer_id} not found")

    # 6. Construct quote with frozen snapshot
    quote = BulkQuote(
        customer_id=customer_id,
        product_id=product_id,
        product_title=item_title,
        product_slug=item_slug,
        base_price_minor=base_price,
        currency="USD",
        custom_design=data.custom_design,
        custom_kind=custom_kind,
        quantity=data.quantity,
        target_delivery_date=data.target_delivery_date,
        destination_country=data.destination_country.upper(),
        breakdown_notes=data.breakdown_notes.strip(),
        status=QuoteStatus.PENDING,
    )
    try:
        quote = await repository.create_bulk(db, quote)
    except IntegrityError as exc:
        if product_id is None:
            raise
        raise DuplicatePendingQuoteError(product_id) from exc

    # 7. Atomic outbox notifications
    customer_name = (
        f"{customer.first_name or ''} {customer.last_name or ''}".strip() or customer.email
    )
    quote_details = (
        f"Quantity: {quote.quantity}\n"
        f"Destination: {quote.destination_country}\n"
        f"Target Date: {quote.target_delivery_date or 'Flexible'}\n"
        f"Notes: {quote.breakdown_notes}"
    )

    await dispatch.enqueue_quote_received(
        db,
        quote_id=quote.id,
        quote_type="bulk order",
        item_title=item_title,
        details=quote_details,
        to_email=customer.email,
        to_name=customer.first_name or "",
        customer_id=customer_id,
    )

    await dispatch.enqueue_admin_quote_alert(
        db,
        quote_id=quote.id,
        quote_type="bulk order",
        item_title=item_title,
        customer_name=customer_name,
        customer_email=customer.email,
        details=quote_details,
    )

    return _to_bulk_response(quote)


async def get_customer_quotes(
    db: AsyncSession, customer_id: uuid.UUID
) -> CustomerQuotesListResponse:
    """Fetch all quotes submitted by the authenticated customer."""
    p_quotes, b_quotes = await repository.get_for_customer(db, customer_id)
    return CustomerQuotesListResponse(
        personalisation=[_to_personalisation_response(q) for q in p_quotes],
        bulk=[_to_bulk_response(q) for q in b_quotes],
    )


async def admin_update_personalisation_quote(
    db: AsyncSession, admin: Admin, quote_id: uuid.UUID, data: QuoteAdminUpdateRequest
) -> PersonalisationQuoteResponse:
    """Update status, log audit event, and optionally notify customer."""
    quote = await repository.get_personalisation_by_id(db, quote_id, lock=True)
    if quote is None:
        raise QuoteNotFoundError(quote_id)

    if quote.status != QuoteStatus.PENDING and data.status != quote.status:
        raise InvalidQuoteTransitionError(quote.status.value, data.status.value)

    if data.status == QuoteStatus.DECLINED and not data.decline_reason:
        raise DeclineReasonRequiredError()

    quote.status = data.status
    if data.admin_notes is not None:
        quote.admin_notes = data.admin_notes.strip() if data.admin_notes else None
    quote.handled_by = admin.id
    quote.handled_at = datetime.now(UTC)

    if data.status == QuoteStatus.DECLINED:
        quote.decline_reason = data.decline_reason
        quote.customer_message = data.customer_message.strip() if data.customer_message else None

    await db.flush()
    await db.refresh(quote)

    await audit.record(
        db,
        admin,
        "quote_handled",
        "personalisation_quote",
        quote.id,
        status=data.status.value,
        decline_reason=data.decline_reason.value if data.decline_reason else None,
        notified=data.notify_customer,
    )

    if data.status == QuoteStatus.DECLINED and data.notify_customer:
        customer = await db.get(Customer, quote.customer_id)
        if customer:
            await dispatch.enqueue_quote_declined(
                db,
                quote_id=quote.id,
                item_title=f"{quote.product_title} - {quote.variant_title}",
                customer_message=data.customer_message,
                to_email=customer.email,
                to_name=customer.first_name or "",
                customer_id=customer.id,
            )

    return _to_personalisation_response(quote)


async def admin_update_bulk_quote(
    db: AsyncSession, admin: Admin, quote_id: uuid.UUID, data: QuoteAdminUpdateRequest
) -> BulkQuoteResponse:
    """Update status, log audit event, and optionally notify customer."""
    quote = await repository.get_bulk_by_id(db, quote_id, lock=True)
    if quote is None:
        raise QuoteNotFoundError(quote_id)

    if quote.status != QuoteStatus.PENDING and data.status != quote.status:
        raise InvalidQuoteTransitionError(quote.status.value, data.status.value)

    if data.status == QuoteStatus.DECLINED and not data.decline_reason:
        raise DeclineReasonRequiredError()

    quote.status = data.status
    if data.admin_notes is not None:
        quote.admin_notes = data.admin_notes.strip() if data.admin_notes else None
    quote.handled_by = admin.id
    quote.handled_at = datetime.now(UTC)

    if data.status == QuoteStatus.DECLINED:
        quote.decline_reason = data.decline_reason
        quote.customer_message = data.customer_message.strip() if data.customer_message else None

    await db.flush()
    await db.refresh(quote)

    await audit.record(
        db,
        admin,
        "quote_handled",
        "bulk_quote",
        quote.id,
        status=data.status.value,
        decline_reason=data.decline_reason.value if data.decline_reason else None,
        notified=data.notify_customer,
    )

    if data.status == QuoteStatus.DECLINED and data.notify_customer:
        customer = await db.get(Customer, quote.customer_id)
        if customer:
            await dispatch.enqueue_quote_declined(
                db,
                quote_id=quote.id,
                item_title=quote.product_title,
                customer_message=data.customer_message,
                to_email=customer.email,
                to_name=customer.first_name or "",
                customer_id=customer.id,
            )

    return _to_bulk_response(quote)


async def list_quotes_for_admin(
    db: AsyncSession,
    quote_type: str = "all",
    status: QuoteStatus | None = QuoteStatus.PENDING,
    page: int = 1,
    page_size: int = 20,
) -> AdminQuotePageResponse:
    """Paginated quote list for staff review console."""
    items, total = await repository.list_admin_quotes(
        db, quote_type=quote_type, status=status, page=page, page_size=page_size
    )
    pages = ceil(total / page_size) if page_size else 0
    return AdminQuotePageResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


# --- Serialization Helpers ---


def _to_personalisation_response(quote: PersonalisationQuote) -> PersonalisationQuoteResponse:
    return PersonalisationQuoteResponse(
        id=quote.id,
        status=quote.status,
        category=quote.category,
        note=quote.note,
        variant=FrozenVariantSnapshot(
            id=quote.variant_id,
            sku=quote.sku,
            title=quote.variant_title,
            product_id=quote.product_id,
            product_title=quote.product_title,
            price_minor=quote.price_minor,
            currency=quote.currency,
            attributes=quote.attributes,
        ),
        decline_reason=quote.decline_reason,
        customer_message=quote.customer_message,
        created_at=quote.created_at,
        updated_at=quote.updated_at,
    )


def _to_bulk_response(quote: BulkQuote) -> BulkQuoteResponse:
    return BulkQuoteResponse(
        id=quote.id,
        status=quote.status,
        product=FrozenProductSnapshot(
            id=quote.product_id,
            title=quote.product_title,
            slug=quote.product_slug,
            base_price_minor=quote.base_price_minor,
            currency=quote.currency,
        ),
        quantity=quote.quantity,
        target_delivery_date=quote.target_delivery_date,
        destination_country=quote.destination_country,
        breakdown_notes=quote.breakdown_notes,
        custom_design=quote.custom_design,
        product_kind=quote.custom_kind,
        decline_reason=quote.decline_reason,
        customer_message=quote.customer_message,
        created_at=quote.created_at,
        updated_at=quote.updated_at,
    )
