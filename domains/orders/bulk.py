"""Admin-created bulk and event orders.

The owner makes a custom product, agrees a price with the buyer and creates the order here for
that buyer, who then pays it from their own account like any other order. The same builder
serves single and bulk orders: below BULK_MIN_UNITS the order is `standard` and none of the
bulk rules apply, except the floor, which protects the margin on both.

The floor is the least the items may total. It is derived only from server truth (the catalog
cost, the provider's live shipping quote for exactly this order, a configured estimate of the
tax the provider charges); nothing in a request can move it. Money is integer minor units, and
`Decimal` where a percentage is applied.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    SUPPORTED_CURRENCIES,
    bulk_blocked_print_provider_ids,
    bulk_cost_tax_percent,
    bulk_max_units,
    bulk_min_units,
    frontend_base_url,
)
from domains.catalog import repository as catalog_repo
from domains.catalog import rules
from domains.catalog.models import ProductStatus, Variant
from domains.customers import repository as customers_repo
from domains.customers.errors import AddressNotFoundError
from domains.customers.models import Customer
from domains.fulfillment import repository as fulfillment_repo
from domains.fulfillment.models import ProviderVariantMap
from domains.fulfillment.shipping import ShippingCost
from domains.inventory import repository as inventory_repo
from domains.orders import repository
from domains.orders import service as orders_service
from domains.orders.bulk_schemas import (
    BulkCreateRequest,
    BulkExpectation,
    BulkFloor,
    BulkOrderQuoteLine,
    BulkOrderQuoteRequest,
    BulkOrderQuoteResponse,
)
from domains.orders.errors import (
    BulkQuantityError,
    BulkRequiresPrintifyError,
    BuyerNotFoundError,
    CostUnknownError,
    MixedPrintProvidersError,
    PriceBelowFloorError,
    PrintProviderBlockedError,
    PrintProviderUnknownError,
    ProductArchivedError,
    ShippingNotLiveError,
    UnsupportedCurrencyError,
    VariantNotFoundError,
    VariantUnavailableError,
)
from domains.orders.models import (
    ORDER_KIND_BULK,
    ORDER_KIND_STANDARD,
    Order,
    OrderEventKind,
    OrderItem,
    OrderStatus,
)
from domains.orders.pricing import PriceBreakdown, PricedLine, choose_provider, price
from shared.fx import FxRate, to_usd_minor

# Where the buyer opens and pays the order on the storefront (`src/routes/orders/[id]`). The one
# place the path is written, so changing it is a one-line edit.
ORDER_PAGE_PATH = "/orders"

# Printify's published shipping discount applies to a local provider in these countries.
_SHIPPING_DISCOUNT_COUNTRIES = frozenset({"US", "CA", "DE"})

PRINTIFY = "printify"


def order_pay_url(order_id: UUID) -> str:
    """The buyer's own order page, where an unpaid order shows its pay step. Not a magic link:
    only the order's customer, signed in, can open it."""
    return f"{frontend_base_url().rstrip('/')}{ORDER_PAGE_PATH}/{order_id}"


@dataclass(frozen=True)
class BulkLine:
    """One order line resolved against the catalog. Prices are USD minor units per unit."""

    variant: Variant
    quantity: int
    regular_unit_usd: int
    set_unit_usd: int


@dataclass(frozen=True)
class BulkAssessment:
    kind: str
    print_provider_id: str | None
    shipping_discount_expected: bool


@dataclass
class Prepared:
    """Everything a quote or a create needs, computed once by the same path."""

    customer: Customer
    currency: str
    rate: FxRate | None
    dest: orders_service.Destination
    lines: list[BulkLine]
    quote_lines: list[tuple]
    provider: str
    assessment: BulkAssessment
    shipping: ShippingCost
    shipping_charged_usd: int
    breakdown: PriceBreakdown
    floor: BulkFloor
    regular_subtotal_minor: int


def compute_floor(
    lines: list[BulkLine], provider_shipping_usd: int, shipping_charged_usd: int, country: str
) -> BulkFloor:
    """The least the order's items may total, checked on the whole order in USD.

    cost + the provider's shipping for this exact order + an estimate of the tax the provider
    charges on the cost, less the shipping the buyer pays on top. One cheap line can be offset
    by a dearer one, so the comparison is on the sum. The items must also beat the cost by at
    least one unit even when shipping alone would cover the rest. A line without a known cost
    fails closed: no floor can be computed for it."""
    cost_total = 0
    for line in lines:
        cost = rules.cost_minor(line.variant)
        if cost is None:
            raise CostUnknownError(line.variant.id)
        cost_total += cost * line.quantity
    percent = bulk_cost_tax_percent(country)
    tax = int((Decimal(cost_total) * percent / Decimal(100)).to_integral_value(ROUND_CEILING))
    total = cost_total + provider_shipping_usd + tax
    items_total = sum(line.set_unit_usd * line.quantity for line in lines)
    return BulkFloor(
        cost_usd_minor=cost_total,
        provider_shipping_usd_minor=provider_shipping_usd,
        tax_allowance_usd_minor=tax,
        total_usd_minor=total,
        shipping_charged_usd_minor=shipping_charged_usd,
        min_items_usd_minor=max(total - shipping_charged_usd, cost_total + 1),
        headroom_usd_minor=items_total + shipping_charged_usd - total,
    )


def _print_provider_ids(lines: list[BulkLine], maps: list[ProviderVariantMap]) -> list[str | None]:
    by_variant = {m.variant_id: m for m in maps if m.provider == PRINTIFY}
    ids: list[str | None] = []
    for line in lines:
        found = by_variant.get(line.variant.id)
        value = (found.provider_refs or {}).get("print_provider_id") if found else None
        # Compared as strings: the sync writes an integer, the setting is a list of strings.
        ids.append(None if value is None or isinstance(value, bool) else str(value))
    return ids


def assess_bulk(
    lines: list[BulkLine], maps: list[ProviderVariantMap], country: str, provider: str
) -> BulkAssessment:
    """Which kind of order this is and whether it may be one.

    Below the threshold it is a standard order with no bulk checks. From the threshold it must
    stay under the ceiling, come from Printify, and use one print provider that is not blocked
    (Printify Choice, id 99: the seller does not pick its manufacturer and it showed no bulk
    discount). Different products from one provider may share an order. Whether the provider
    is bulk eligible is the owner's check when designing the product: the code cannot see it."""
    units = sum(line.quantity for line in lines)
    ids = _print_provider_ids(lines, maps)
    known = {i for i in ids if i is not None}
    if units < bulk_min_units():
        return BulkAssessment(
            ORDER_KIND_STANDARD, next(iter(known)) if len(known) == 1 else None, False
        )
    if units > bulk_max_units():
        raise BulkQuantityError(bulk_min_units(), bulk_max_units())
    if provider != PRINTIFY:
        raise BulkRequiresPrintifyError(provider)
    if any(i is None for i in ids):
        raise PrintProviderUnknownError()
    if len(known) > 1:
        raise MixedPrintProvidersError()
    (only,) = known
    if only in bulk_blocked_print_provider_ids():
        raise PrintProviderBlockedError(only)
    return BulkAssessment(ORDER_KIND_BULK, only, country.upper() in _SHIPPING_DISCOUNT_COUNTRIES)


async def _destination(
    db: AsyncSession, customer: Customer, request: BulkOrderQuoteRequest
) -> orders_service.Destination:
    if request.address_id is not None:
        address = await customers_repo.get_address(db, customer.id, request.address_id)
        if address is None:
            raise AddressNotFoundError(request.address_id)
        phone = address.phone or customer.phone
        values = {
            k: getattr(address, k)
            for k in (
                "first_name",
                "last_name",
                "line1",
                "line2",
                "city",
                "province",
                "postal_code",
                "country",
            )
        }
    else:
        inline = request.shipping_address
        assert inline is not None
        phone = inline.phone or customer.phone
        values = inline.model_dump(
            include={
                "first_name",
                "last_name",
                "line1",
                "line2",
                "city",
                "province",
                "postal_code",
                "country",
            }
        )
    return orders_service.Destination(phone=phone, **values)


async def _prepare(
    db: AsyncSession, request: BulkOrderQuoteRequest | BulkCreateRequest
) -> Prepared:
    customer = await customers_repo.get_customer(db, request.customer_id)
    if customer is None or customer.deleted_at is not None:
        raise BuyerNotFoundError(request.customer_id)
    currency = (request.currency or customer.preferred_currency).upper()
    if currency not in SUPPORTED_CURRENCIES:
        raise UnsupportedCurrencyError(currency)
    rate = await orders_service.rate_for(db, currency)
    dest = await _destination(db, customer, request)

    found = await catalog_repo.get_variants_with_status(db, [ln.variant_id for ln in request.lines])
    lines: list[BulkLine] = []
    now = datetime.now(UTC)
    for given in request.lines:
        hit = found.get(given.variant_id)
        if hit is None:
            raise VariantNotFoundError(given.variant_id)
        variant, status = hit
        if status == ProductStatus.ARCHIVED:
            raise ProductArchivedError(given.variant_id)
        # Judged without the product status: an event product stays DRAFT, so the storefront
        # cannot sell it, yet the owner can still order it for its buyer.
        reason = rules.unavailable_reason(variant, None, rate, currency=currency, now=now)
        if reason is not None:
            raise VariantUnavailableError(given.variant_id, reason)
        lines.append(
            BulkLine(
                variant=variant,
                quantity=given.quantity,
                regular_unit_usd=variant.price_minor,
                set_unit_usd=given.unit_price_usd_minor or variant.price_minor,
            )
        )

    maps = await fulfillment_repo.list_maps(db, [line.variant.id for line in lines])
    availability: dict[str, dict[str, int]] = {}
    for line in lines:
        for prov, qty, _ in await inventory_repo.levels_for_sku(db, line.variant.sku):
            availability.setdefault(prov.value, {})[line.variant.sku] = qty
    provider, _ = choose_provider([line.variant.sku for line in lines], availability)
    # Refused before the provider is asked anything: a quote that cannot become an order should
    # not spend a live shipping request.
    assessment = assess_bulk(lines, maps, dest.country, provider)

    quote_lines = [
        (
            line.variant.id,
            line.variant.sku,
            line.variant.title,
            line.quantity,
            rules.price_for(line.variant, rate),
            rules.cost_minor(line.variant),
        )
        for line in lines
    ]
    shipping = await orders_service.shipping_for(db, provider, quote_lines, dest, now)
    shipping_charged = orders_service.customer_shipping_usd(shipping.usd_minor)
    floor = compute_floor(lines, shipping.usd_minor, shipping_charged, dest.country)

    breakdown = price(
        [
            PricedLine(sku=ln.variant.sku, quantity=ln.quantity, unit_minor=ln.set_unit_usd)
            for ln in lines
        ],
        dest.country,
        availability,
        shipping_charged,
        rate,
        shipping_rule=f"Standard shipping to {dest.country}",
        allow_free_shipping=False,
    )
    # The provider is the one the order will route to, whatever availability says.
    breakdown = breakdown.model_copy(
        update={
            "provider": provider,
            "shipping_quote": {
                "source": shipping.source,
                "rule": shipping.rule,
                "provider_usd_minor": shipping.usd_minor,
                "charged_usd_minor": shipping_charged,
                "quoted_at": shipping.quoted_at.isoformat(),
            },
        }
    )
    regular_subtotal = sum(rules.price_for(ln.variant, rate) * ln.quantity for ln in lines)
    return Prepared(
        customer=customer,
        currency=currency,
        rate=rate,
        dest=dest,
        lines=lines,
        quote_lines=quote_lines,
        provider=provider,
        assessment=assessment,
        shipping=shipping,
        shipping_charged_usd=shipping_charged,
        breakdown=breakdown,
        floor=floor,
        regular_subtotal_minor=regular_subtotal,
    )


def _saving(prepared: Prepared) -> int:
    """What the buyer saves against buying the same items one at a time at regular prices.
    Never negative: a price above regular shows no saving."""
    return max(prepared.regular_subtotal_minor - prepared.breakdown.subtotal_minor, 0)


async def quote_bulk(db: AsyncSession, request: BulkOrderQuoteRequest) -> BulkOrderQuoteResponse:
    """Price an order and show the floor, writing nothing, so the owner can see the headroom
    before choosing prices. A shipping answer that came from saved rates is reported in
    `shipping_source`; only creating refuses it."""
    prepared = await _prepare(db, request)
    by_sku = {line.sku: line for line in prepared.breakdown.lines}
    breakdown = prepared.breakdown
    return BulkOrderQuoteResponse(
        kind=prepared.assessment.kind,
        currency=prepared.currency,
        lines=[
            BulkOrderQuoteLine(
                variant_id=ln.variant.id,
                sku=ln.variant.sku,
                title=ln.variant.title,
                quantity=ln.quantity,
                cost_unit_usd_minor=rules.cost_minor(ln.variant) or 0,
                regular_unit_usd_minor=ln.regular_unit_usd,
                set_unit_usd_minor=ln.set_unit_usd,
                unit_minor=by_sku[ln.variant.sku].unit_minor,
                line_total_minor=by_sku[ln.variant.sku].line_total_minor,
            )
            for ln in prepared.lines
        ],
        subtotal_minor=breakdown.subtotal_minor,
        shipping_minor=breakdown.shipping_minor,
        tax_minor=breakdown.tax_minor,
        total_minor=breakdown.total_minor,
        regular_subtotal_minor=prepared.regular_subtotal_minor,
        you_save_minor=_saving(prepared),
        floor=prepared.floor,
        shipping_source=prepared.shipping.source,
        expectation=BulkExpectation(
            shipping_discount_expected=prepared.assessment.shipping_discount_expected
        ),
    )


def _bulk_meta(prepared: Prepared, actor: str) -> dict:
    """The admin-only pricing record. Variant ids are kept next to product ids because the
    link from an order line to its variant disappears when the event product is retired."""
    lines = prepared.lines
    return {
        "created_by": actor,
        "product_ids": sorted({str(ln.variant.product_id) for ln in lines}),
        "variant_ids": [str(ln.variant.id) for ln in lines],
        "cost_unit_usd_minor": {ln.variant.sku: rules.cost_minor(ln.variant) for ln in lines},
        "regular_unit_usd_minor": {ln.variant.sku: ln.regular_unit_usd for ln in lines},
        "set_unit_usd_minor": {ln.variant.sku: ln.set_unit_usd for ln in lines},
        "floor": prepared.floor.model_dump(),
        "tax_estimate_percent": str(bulk_cost_tax_percent(prepared.dest.country)),
        "print_provider_id": prepared.assessment.print_provider_id,
        "expect_shipping_discount": prepared.assessment.shipping_discount_expected,
        "threshold": bulk_min_units(),
        "shipping_source": prepared.shipping.source,
    }


async def create_bulk_order(
    db: AsyncSession, *, actor: str, request: BulkCreateRequest, idempotency_key: str
) -> tuple[Order, bool]:
    """Create the buyer's order. Returns (order, created); the same key returns the same order
    and writes nothing more. Every refusal happens before a row is written."""
    existing = await repository.get_order_by_key(db, request.customer_id, idempotency_key)
    if existing is not None:
        return existing, False

    prepared = await _prepare(db, request)
    kind = prepared.assessment.kind
    # Saved rates carry no bulk discount, so a bulk order priced from them would overcharge the
    # buyer. The owner retries until the provider answers.
    if kind == ORDER_KIND_BULK and prepared.shipping.source == "saved_rates":
        raise ShippingNotLiveError(prepared.shipping.source)
    items_usd = sum(ln.set_unit_usd * ln.quantity for ln in prepared.lines)
    if items_usd < prepared.floor.min_items_usd_minor:
        raise PriceBelowFloorError(prepared.floor.min_items_usd_minor, items_usd)

    breakdown = prepared.breakdown
    order = Order(
        order_number=await orders_service.generate_order_number(db),
        customer_id=prepared.customer.id,
        status=OrderStatus.PENDING_PAYMENT,
        idempotency_key=idempotency_key,
        total_minor=breakdown.total_minor,
        total_usd_minor=to_usd_minor(breakdown.total_minor, prepared.rate),
        currency=prepared.currency,
        provider=prepared.provider,
        shipping_address=prepared.dest.snapshot(),
        price_breakdown=breakdown.model_dump(),
        kind=kind,
        bulk_meta=_bulk_meta(prepared, actor),
        bulk_regular_subtotal_minor=prepared.regular_subtotal_minor,
        items=[
            OrderItem(
                variant_id=vid,
                sku=sku,
                title=title,
                quantity=qty,
                unit_minor=unit,
                cost_minor=cost,
                cost_currency="USD" if cost is not None else None,
                discount_minor=0,
            )
            for vid, sku, title, qty, unit, cost in _items_for(prepared)
        ],
    )
    try:
        async with db.begin_nested():
            await repository.save(db, order)
    except IntegrityError:
        # Lost a race with the same key: the unique constraint guarantees the winner exists.
        winner = await repository.get_order_by_key(db, request.customer_id, idempotency_key)
        if winner is None:
            raise
        return winner, False
    await repository.record_event(db, order, OrderEventKind.CREATED, actor)
    # Hidden from the customer: not in the event allowlist.
    await repository.record_event(
        db,
        order,
        OrderEventKind.ADJUSTMENT,
        actor,
        meta={"bulk_order_created": {"kind": kind, "floor_minor": prepared.floor.total_usd_minor}},
    )
    await db.refresh(order, attribute_names=["items"])
    await fulfillment_repo.freeze_print_files(
        db,
        [(item.id, item.variant_id) for item in order.items if item.variant_id is not None],
        order.provider,
    )
    if request.notify_buyer:
        from workers import dispatch

        await dispatch.enqueue_bulk_order_ready(
            db,
            order_id=order.id,
            order_number=order.order_number,
            total_minor=order.total_minor,
            currency=order.currency,
            to_email=prepared.customer.email,
            to_name=prepared.customer.first_name or "there",
            link=order_pay_url(order.id),
        )
    await db.refresh(order, attribute_names=["items", "events"])
    return order, True


def _items_for(prepared: Prepared) -> list[tuple]:
    """(variant id, sku, title, quantity, unit in the order currency, USD cost) per line, as
    checkout writes them: the unit is what the price breakdown charged."""
    by_sku = {line.sku: line for line in prepared.breakdown.lines}
    return [
        (vid, sku, title, qty, by_sku[sku].unit_minor, cost)
        for vid, sku, title, qty, _unit, cost in prepared.quote_lines
    ]
