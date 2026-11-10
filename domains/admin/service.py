"""Admin logic: review queue reads plus compensated writes.

Review queue surfaces orders that need a human: stale unpaid, paid but
unrouted, open claims, and fulfillments stuck on unmapped provider states.
Writes are reasoned + confirmed, and every one ledger an order event with
the admin identity attached.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import SUPPORTED_CURRENCIES, fx_max_age_hours
from domains.admin.errors import ADMIN_CREATED, OverrideNotAllowedError, UnconfirmedError
from domains.admin.schemas import ReviewItem
from domains.catalog.models import Product
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.models import Fulfillment, FulfillmentStatus
from domains.orders import service as orders_service
from domains.orders.models import Order, OrderStatus
from domains.payments import repository as payments_repo
from domains.payments.models import PaymentReviewKind, PaymentReviewStatus, RefundRequestStatus
from domains.webhooks import repository as webhooks_repo
from shared.fx import snapshot_to_usd_minor

STALE_UNPAID_HOURS = 24


def _need_confirmation(confirmed: bool) -> None:
    """Raise an UnconfirmedError if the confirmed flag is not True.

    :param confirmed: Boolean flag indicating explicit administrative confirmation.
    :return: None.
    """
    if confirmed is not True:
        raise UnconfirmedError()


async def review_queue(db: AsyncSession) -> list[ReviewItem]:
    """Assemble action items across domains that require administrative review.

    :param db: Database session.
    :return: Ordered list of review items.
    """
    items: list[ReviewItem] = []
    stale_before = datetime.now(UTC) - timedelta(hours=STALE_UNPAID_HOURS)

    unpaid = (
        await db.execute(
            select(Order).where(
                Order.status == OrderStatus.PENDING_PAYMENT, Order.created_at < stale_before
            )
        )
    ).scalars()
    for order in unpaid:
        items.append(
            ReviewItem(
                kind="stale_unpaid",
                order_id=order.id,
                detail=f"unpaid for >{STALE_UNPAID_HOURS}h",
                created_at=order.created_at,
            )
        )

    paid_unrouted = (
        await db.execute(
            select(Order).where(Order.status == OrderStatus.PAID).order_by(Order.created_at)
        )
    ).scalars()
    now = datetime.now(UTC)
    for order in paid_unrouted:
        from domains.fulfillment import repository as fulfillment_repo

        routed = await fulfillment_repo.get_for_order(db, order.id)
        if routed is not None:
            continue
        release_at = fulfillment_service.hold_ends_at(order)
        if release_at is not None and release_at > now:
            # Inside its production hold: expected, not a problem. Shown so staff can see it.
            items.append(
                ReviewItem(
                    kind="held",
                    order_id=order.id,
                    detail=(
                        f"gift, in its refund hold until {release_at.isoformat()}"
                        if order.is_gift
                        else f"on hold until {release_at.isoformat()}"
                    ),
                    created_at=order.created_at,
                )
            )
            continue
        if fulfillment_service.awaiting_owner(order, routed=False, now=now):
            # By design never sent automatically: the owner types the gift message into the
            # print dashboard and then sends it. Waiting here is expected, not a fault.
            items.append(
                ReviewItem(
                    kind="gift_awaiting_owner",
                    order_id=order.id,
                    detail="gift, awaiting owner: type the message into Printify, then send it",
                    created_at=order.created_at,
                )
            )
            continue
        items.append(
            ReviewItem(
                kind="paid_unrouted",
                order_id=order.id,
                detail="paid but never routed"
                + ("" if release_at is not None else " (no automatic release: route it by hand)"),
                created_at=order.created_at,
            )
        )

    from domains.ops.models import DeadLetter

    failed = (
        await db.execute(
            select(DeadLetter)
            .where(
                DeadLetter.task_name.in_(
                    (
                        "fulfillment.auto_release",
                        "fulfillment.auto_release_ambiguous",
                        "shipping.underquoted",
                    )
                )
            )
            .order_by(DeadLetter.updated_at.desc())
            .limit(100)
        )
    ).scalars()
    for letter in failed:
        try:
            order_ref = UUID(letter.dedupe_key)
        except ValueError:
            order_ref = None
        items.append(
            ReviewItem(
                kind=letter.task_name.replace("fulfillment.", "").replace("shipping.", "shipping_"),
                order_id=order_ref,
                detail=f"{letter.last_error} (attempts: {letter.attempts})",
                created_at=letter.updated_at,
            )
        )

    pending_refunds, _ = await payments_repo.list_refund_requests_admin(
        db, RefundRequestStatus.REQUESTED, 100, 0
    )
    for req, order_id, _payment_status in pending_refunds:
        items.append(
            ReviewItem(
                kind="refund_requested",
                order_id=order_id,
                detail=f"refund of {req.amount_minor} ({req.reason}) awaiting a decision",
                created_at=req.created_at,
            )
        )

    open_reviews, _ = await payments_repo.list_review_rows(
        db, PaymentReviewStatus.OPEN, None, 100, 0
    )
    for row in open_reviews:
        review = row.review
        items.append(
            ReviewItem(
                kind=(
                    "payment_under_review"
                    if review.kind == PaymentReviewKind.MISMATCH
                    else "duplicate_charge"
                ),
                order_id=row.order_id,
                detail=(
                    f"{review.why}: provider captured {review.charged_minor} "
                    f"{review.charged_currency}, order payment {row.expected_minor}"
                ),
                created_at=review.created_at,
            )
        )

    claims, _ = await webhooks_repo.list_claims(db, 100, 0)
    for claim in claims:
        if claim.status.value == "opened":
            items.append(
                ReviewItem(
                    kind="open_claim",
                    order_id=claim.order_id,
                    detail=f"{claim.kind.value} claim open",
                    created_at=claim.created_at,
                )
            )

    stuck = (
        await db.execute(select(Fulfillment).where(Fulfillment.status == FulfillmentStatus.CREATED))
    ).scalars()
    for fulfillment in stuck:
        items.append(
            ReviewItem(
                kind="fulfillment_created",
                order_id=fulfillment.order_id,
                detail="created but never confirmed routed",
                created_at=fulfillment.created_at,
            )
        )

    items.extend(await _catalog_money_items(db))
    return items


# Catalog findings per kind that one response carries (newest first); the rest is
# summarized in a `queue_truncated` item so a long tail is never silently dropped.
MAX_CATALOG_ITEMS_PER_KIND = 200


async def _catalog_money_items(db: AsyncSession) -> list[ReviewItem]:
    """Scan EVERY product for two money signals, paging through the catalog:

    - price_drift: retail differs from the provider's price (sync records
      provider_price_minor but never moves retail unless sync.manage_price is set).
    - below_cost: retail is at or under the provider's production cost, so each
      sale loses money.

    :param db: Database session.
    :return: List of catalog pricing review items.
    """
    from domains.catalog import repository as catalog_repo
    from domains.catalog import rules
    from domains.catalog.models import ProductStatus

    drift: list[ReviewItem] = []
    below: list[ReviewItem] = []
    async for page in catalog_repo.iter_products(db):
        for product in page:
            if product.status == ProductStatus.ARCHIVED:
                continue
            sync = (product.metafields or {}).get("sync", {}) or {}
            if not sync.get("manage_price"):
                drifted = sum(
                    1
                    for v in product.variants
                    if (v.attributes or {}).get("provider_price_minor") is not None
                    and v.price_minor != (v.attributes or {})["provider_price_minor"]
                )
                if drifted:
                    drift.append(
                        ReviewItem(
                            kind="price_drift",
                            product_id=product.id,
                            detail=f"{drifted} variant(s) priced off provider",
                            created_at=product.updated_at,
                        )
                    )
            loss = sum(1 for v in product.variants if rules.is_listed(v) and rules.is_below_cost(v))
            if loss:
                below.append(
                    ReviewItem(
                        kind="below_cost",
                        product_id=product.id,
                        detail=f"{loss} variant(s) priced at or below production cost",
                        created_at=product.updated_at,
                    )
                )

    out: list[ReviewItem] = []
    for kind, found in (("price_drift", drift), ("below_cost", below)):
        found.sort(key=lambda item: item.created_at, reverse=True)
        out.extend(found[:MAX_CATALOG_ITEMS_PER_KIND])
        if len(found) > MAX_CATALOG_ITEMS_PER_KIND:
            hidden = len(found) - MAX_CATALOG_ITEMS_PER_KIND
            out.append(
                ReviewItem(
                    kind="queue_truncated",
                    detail=f"{hidden} more {kind} item(s) not shown; fix the newest first",
                    created_at=datetime.now(UTC),
                )
            )
    return out


async def override_total(
    db: AsyncSession, order_id: UUID, new_total_minor: int, reason: str, confirmed: bool, actor: str
) -> Order:
    _need_confirmation(confirmed)
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if order is None:
        from domains.orders.errors import OrderNotFoundError

        raise OrderNotFoundError(order_id)
    if order.status != OrderStatus.PENDING_PAYMENT:
        raise OverrideNotAllowedError(order_id, order.status.value)
    if order.bulk_meta is not None:
        # An admin-created order was priced against a floor (cost, shipping and tax). Letting an
        # override lower it would defeat that: cancel it and create a new one instead.
        raise OverrideNotAllowedError(order_id, ADMIN_CREATED)
    old_total = order.total_minor
    order.total_minor = new_total_minor
    order.total_usd_minor = snapshot_to_usd_minor(
        new_total_minor, order.currency, (order.price_breakdown or {}).get("fx")
    )
    from domains.orders import repository as orders_repo

    await orders_repo.save(db, order)
    await orders_service.record_adjustment(
        db,
        order.id,
        actor,
        {"override": {"from": old_total, "to": new_total_minor, "reason": reason}},
    )
    await db.refresh(order, attribute_names=["items", "events"])
    return order


async def force_fulfilled(
    db: AsyncSession, order_id: UUID, reason: str, confirmed: bool, actor: str
):
    _need_confirmation(confirmed)
    fulfillment = await fulfillment_service.get_for_order(db, order_id)
    if fulfillment.status not in (FulfillmentStatus.ROUTED, FulfillmentStatus.SHIPPED):
        from domains.fulfillment.errors import IllegalFulfillmentTransitionError

        raise IllegalFulfillmentTransitionError(fulfillment.status.value, "fulfilled")
    fulfillment.status = FulfillmentStatus.FULFILLED
    from domains.fulfillment import repository as fulfillment_repo

    await fulfillment_repo.save(db, fulfillment)
    await orders_service.mark_fulfilled(db, order_id, actor)
    await orders_service.record_adjustment(
        db, order_id, actor, {"force_fulfilled": True, "reason": reason}
    )
    return fulfillment


async def cancel_after_route(
    db: AsyncSession, order_id: UUID, reason: str, confirmed: bool, actor: str
):
    _need_confirmation(confirmed)
    fulfillment = await fulfillment_service.cancel(db, order_id, actor=actor)
    await orders_service.record_adjustment(
        db, order_id, actor, {"cancel_after_route": True, "reason": reason}
    )
    return fulfillment


async def _blueprint_enrichment(adapter, raw: dict) -> tuple[dict | None, str | None]:
    """Fetch the size guide and blueprint title for a supplier product.

    Both enrich the sync, and the product still syncs without them.

    :param adapter: Supplier API adapter.
    :param raw: Raw supplier product payload.
    :return: Tuple containing the optional size guide dictionary and optional blueprint title.
    """
    blueprint_id = raw.get("blueprint_id")
    if not isinstance(blueprint_id, int):
        return None, None
    try:
        size_guide = await adapter.get_size_guide(blueprint_id=blueprint_id)
    except Exception:  # noqa: BLE001 (the guide is enrichment; the sync survives without it)
        size_guide = None
    try:
        title = (await adapter.get_blueprint(blueprint_id=blueprint_id)).get("title")
    except Exception:  # noqa: BLE001 (the type is enrichment too)
        title = None
    return size_guide, title if isinstance(title, str) and title.strip() else None


async def printify_import(
    db: AsyncSession,
    printify_product_id: str,
    reason: str,
    confirmed: bool,
    actor: str,
    *,
    mirror_images: bool = False,
    fetch_artwork: bool = True,
) -> tuple[Product, dict]:
    """Import a Printify shop product as a new local product (content +
    availability in one pass). Provider fetch + size guide included."""
    from domains.catalog import printify_sync
    from domains.catalog.errors import ProductNotFoundError
    from domains.fulfillment.adapters import registry

    _need_confirmation(confirmed)
    _ = reason
    _ = actor
    adapter = registry.get("printify")
    raw = await adapter.get_shop_product(printify_product_id=printify_product_id)
    if not raw.get("id"):
        raise ProductNotFoundError(printify_product_id)
    size_guide, blueprint_title = await _blueprint_enrichment(adapter, raw)
    product, report = await printify_sync.import_printify_product(
        db,
        raw,
        size_guide,
        blueprint_title=blueprint_title,
        mirror_images=mirror_images,
        fetch_artwork=fetch_artwork,
    )
    await _availability_pass(db, product, raw)
    return product, report


async def printify_refresh(
    db: AsyncSession,
    product_id: UUID,
    reason: str,
    confirmed: bool,
    actor: str,
    *,
    mirror_images: bool = False,
    fetch_artwork: bool = True,
) -> tuple[Product, dict]:
    """Content sync for an already-imported product. No merchandising writes."""
    from domains.catalog import printify_sync
    from domains.catalog import service as catalog_service
    from domains.fulfillment.adapters import registry

    _need_confirmation(confirmed)
    _ = reason
    _ = actor
    product = await catalog_service.get_by_id(db, product_id)
    pid = ((product.metafields or {}).get("provider", {}) or {}).get("printify_product_id")
    if not pid:
        raise ValueError("product is not linked to Printify")
    adapter = registry.get("printify")
    raw = await adapter.get_shop_product(printify_product_id=str(pid))
    size_guide, blueprint_title = await _blueprint_enrichment(adapter, raw)
    # Lock only after the provider answered: the row lock must not span HTTP calls.
    # (With mirror_images the image downloads still run under it, by design.)
    product = await catalog_service.get_by_id(db, product_id, for_update=True)
    report = await printify_sync.apply_content_sync(
        db,
        product,
        raw,
        size_guide,
        blueprint_title=blueprint_title,
        mirror_images=mirror_images,
        fetch_artwork=fetch_artwork,
    )
    return product, report


async def printify_refresh_all(
    db: AsyncSession, reason: str, confirmed: bool, actor: str
) -> dict[str, int]:
    """Queue a content refresh for every product linked to Printify.

    Each product is its own task, so one slow or failing product cannot hold up or undo the
    rest, and the request answers at once however big the catalog is. A product that already
    has a refresh waiting from this button is not queued twice. Webhook refreshes use their
    own per-delivery key, so they never swallow a newer edit.
    """
    from domains.ops import service as ops_service

    _need_confirmation(confirmed)
    _ = reason
    _ = actor
    rows = (await db.execute(select(Product.id, Product.metafields))).all()
    queued = already = not_linked = 0
    for product_id, metafields in rows:
        pid = ((metafields or {}).get("provider", {}) or {}).get("printify_product_id")
        if not pid:
            not_linked += 1
            continue
        row = await ops_service.enqueue_once(
            db,
            "sync.printify_refresh",
            {"product_id": str(product_id)},
            dedupe_key=f"printify-refresh:{pid}",
        )
        if row is None:
            already += 1
        else:
            queued += 1
    return {"queued": queued, "already_queued": already, "not_linked": not_linked}


async def printify_discover(
    db: AsyncSession,
    reason: str,
    confirmed: bool,
    actor: str,
    *,
    mirror_images: bool = False,
    sync_now: bool = False,
    refresh_existing: bool = False,
) -> dict:
    """Discover products from Printify: import missing products and optionally refresh existing ones.

    If refresh_existing is False (the default), existing products in the local catalog are skipped,
    avoiding redundant network I/O and worker tasks.
    If sync_now is True, imports and refreshes run inline (suitable for CLI or immediate recovery).
    If sync_now is False, missing items are queued as `sync.printify_import` and existing ones (when
    refresh_existing is True) as `sync.printify_refresh`, returning immediate counts for the admin UI.
    """
    from domains.fulfillment.adapters import registry
    from domains.ops import service as ops_service

    _need_confirmation(confirmed)

    adapter = registry.get("printify")
    rows = (await db.execute(select(Product.id, Product.metafields))).all()
    local_by_pid: dict[str, UUID] = {}
    for product_id, metafields in rows:
        pid = ((metafields or {}).get("provider", {}) or {}).get("printify_product_id")
        if pid:
            local_by_pid[str(pid)] = product_id

    discovered = 0
    imported = 0
    imported_queued = 0
    refreshed = 0
    refreshed_queued = 0
    already_queued = 0
    skipped_existing = 0
    failed: list[dict] = []

    async for item in adapter.iter_shop_products(limit=50):
        discovered += 1
        pid = str(item.get("id", ""))
        if not pid:
            continue

        if pid in local_by_pid:
            if not refresh_existing:
                skipped_existing += 1
                continue
            product_id = local_by_pid[pid]
            if sync_now:
                try:
                    async with db.begin_nested():
                        await printify_refresh(
                            db,
                            product_id,
                            reason=reason,
                            confirmed=True,
                            actor=actor,
                            mirror_images=mirror_images,
                        )
                    await db.commit()
                    refreshed += 1
                except Exception as exc:  # noqa: BLE001
                    await db.rollback()
                    failed.append(
                        {"printify_product_id": pid, "action": "refresh", "error": str(exc)}
                    )
            else:
                row = await ops_service.enqueue_once(
                    db,
                    "sync.printify_refresh",
                    {"product_id": str(product_id)},
                    dedupe_key=f"printify-refresh:{pid}",
                )
                if row is None:
                    already_queued += 1
                else:
                    refreshed_queued += 1
        else:
            if sync_now:
                try:
                    async with db.begin_nested():
                        product, _ = await printify_import(
                            db,
                            pid,
                            reason=reason,
                            confirmed=True,
                            actor=actor,
                            mirror_images=mirror_images,
                        )
                    await db.commit()
                    if product is not None:
                        local_by_pid[pid] = product.id
                    imported += 1
                except Exception as exc:  # noqa: BLE001
                    await db.rollback()
                    failed.append(
                        {"printify_product_id": pid, "action": "import", "error": str(exc)}
                    )
            else:
                row = await ops_service.enqueue_once(
                    db,
                    "sync.printify_import",
                    {
                        "printify_product_id": pid,
                        "mirror_images": mirror_images,
                        "reason": reason,
                        "actor": actor,
                    },
                    dedupe_key=f"printify-import:{pid}",
                )
                if row is None:
                    already_queued += 1
                else:
                    imported_queued += 1

    return {
        "discovered": discovered,
        "imported": imported,
        "imported_queued": imported_queued,
        "refreshed": refreshed,
        "refreshed_queued": refreshed_queued,
        "already_queued": already_queued,
        "skipped_existing": skipped_existing,
        "failed": failed,
    }


async def printify_availability(
    db: AsyncSession, product_id: UUID, reason: str, confirmed: bool, actor: str
) -> tuple[Product, dict]:
    """Light availability sync: flags + inventory levels only."""
    from domains.catalog import printify_sync
    from domains.catalog import service as catalog_service
    from domains.fulfillment.adapters import registry

    _need_confirmation(confirmed)
    _ = reason
    _ = actor
    product = await catalog_service.get_by_id(db, product_id)
    pid = ((product.metafields or {}).get("provider", {}) or {}).get("printify_product_id")
    if not pid:
        raise ValueError("product is not linked to Printify")
    adapter = registry.get("printify")
    raw = await adapter.get_shop_product(printify_product_id=str(pid))
    product = await catalog_service.get_by_id(db, product_id, for_update=True)
    report = await printify_sync.apply_availability_sync(db, product, raw)
    return product, report


async def _availability_pass(db: AsyncSession, product: Product, raw: dict) -> dict:
    """Apply supplier availability changes to a product and its variants.

    :param db: Database session.
    :param product: Product model instance.
    :param raw: Raw supplier product payload.
    :return: Availability sync report dictionary.
    """
    from domains.catalog import printify_sync

    assert isinstance(product, Product)
    return await printify_sync.apply_availability_sync(db, product, raw)


MAX_RATE_MOVE_PERCENT = 25.0


def _rate_view(rate, now: datetime):
    """Build a CurrencyRateResponse schema from an FX rate entity.

    :param rate: FxRate entity.
    :param now: Current UTC timestamp.
    :return: Formatted CurrencyRateResponse.
    """
    from domains.admin.schemas import CurrencyRateResponse
    from shared.fx import FxRate

    assert isinstance(rate, FxRate)
    set_at = rate.set_at if rate.set_at.tzinfo else rate.set_at.replace(tzinfo=UTC)
    return CurrencyRateResponse(
        currency=rate.currency,
        per_usd=rate.per_usd,
        round_step_minor=rate.round_step_minor,
        set_at=set_at,
        age_hours=round((now - set_at).total_seconds() / 3600, 2),
        fresh=rate.is_fresh(now, fx_max_age_hours()),
    )


async def set_currency_rate(
    db: AsyncSession,
    currency: str,
    per_usd,
    round_step_minor: int,
    reason: str,
    confirmed: bool,
    allow_large_change: bool,
    actor: str,
):
    """Set the rate that derives a currency's prices from USD. Moves every price in that
    currency, so it needs the same reason and confirmation as a price edit, and a move above
    25% needs a second flag (a mistyped rate would otherwise reprice the whole catalog)."""
    from domains.admin.errors import RateChangeTooLargeError, UnsupportedRateCurrencyError
    from domains.catalog import repository as catalog_repo

    _need_confirmation(confirmed)
    if currency == "USD" or currency not in SUPPORTED_CURRENCIES:
        raise UnsupportedRateCurrencyError(currency)
    current = await catalog_repo.get_rate(db, currency)
    if current is not None and not allow_large_change:
        move = abs(float(per_usd / current.per_usd) - 1) * 100
        if move > MAX_RATE_MOVE_PERCENT:
            raise RateChangeTooLargeError(currency, move)
    rate = await catalog_repo.upsert_rate(db, currency, per_usd, round_step_minor, actor, reason)
    return _rate_view(rate, datetime.now(UTC))


async def list_currency_rates(db: AsyncSession):
    """List all configured currency rates, missing currencies, and recent rate changes.

    :param db: Database session.
    :return: CurrencyRatesResponse containing active rates, missing currencies, and history.
    """
    from domains.admin.schemas import CurrencyRatesResponse
    from domains.catalog import repository as catalog_repo

    now = datetime.now(UTC)
    rates = await catalog_repo.list_rates(db)
    changes = await catalog_repo.recent_rate_changes(db)
    return CurrencyRatesResponse(
        rates=[_rate_view(rate, now) for rate in rates.values()],
        missing=sorted(c for c in SUPPORTED_CURRENCIES if c != "USD" and c not in rates),
        recent_changes=changes,  # type: ignore[arg-type]
    )


def mask_phone(phone: str | None) -> str | None:
    """Mask a phone number preserving the country prefix and last four digits.

    +14155550100 -> +*******0100: enough to recognise, not enough to call.

    :param phone: Raw E.164 phone string or None.
    :return: Masked phone string or None.
    """
    if not phone:
        return None
    return phone[:1] + "*" * max(len(phone) - 5, 0) + phone[-4:]


async def list_customers(db: AsyncSession, email_prefix: str | None, page: int, page_size: int):
    """Search and paginate customer summaries for the admin console.

    :param db: Database session.
    :param email_prefix: Optional email search prefix.
    :param page: 1-based page number.
    :param page_size: Number of customers per page.
    :return: Tuple of customer summaries list and total count.
    """
    from domains.admin.schemas import AdminCustomerSummary
    from domains.customers import repository as customers_repo

    rows, total = await customers_repo.search_customers(
        db, email_prefix, page_size, (page - 1) * page_size
    )
    return [
        AdminCustomerSummary(
            id=c.id,
            email=c.email,
            first_name=c.first_name,
            last_name=c.last_name,
            phone_masked=mask_phone(c.phone),
            preferred_currency=c.preferred_currency,
            created_at=c.created_at,
        )
        for c in rows
    ], total


async def get_customer_for_admin(db: AsyncSession, customer_id: UUID, actor: str):
    """Retrieve full customer details including decrypted phone, logging the disclosure.

    The disclosure is logged first in the same transaction so no read of personal data can
    happen without a trace.

    :param db: Database session.
    :param customer_id: Target customer UUID.
    :param actor: Identifier of the admin performing the disclosure.
    :return: AdminCustomerDetail with addresses and decrypted phone.
    """
    from domains.admin.schemas import AdminCustomerDetail
    from domains.customers import repository as customers_repo
    from domains.customers.errors import InvalidCredentialsError

    customer = await customers_repo.get_customer(db, customer_id)
    if customer is None:
        raise InvalidCredentialsError()
    await customers_repo.log_access(db, customer.id, actor, "phone")
    addresses, _ = await customers_repo.list_addresses(db, customer.id, 100, 0)
    return AdminCustomerDetail(
        id=customer.id,
        email=customer.email,
        first_name=customer.first_name,
        last_name=customer.last_name,
        phone=customer.phone,
        preferred_currency=customer.preferred_currency,
        created_at=customer.created_at,
        addresses=addresses,  # type: ignore[arg-type]
    )
