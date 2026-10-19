"""Analytics insights: counts only, small groups withheld, first events measured over the whole
history, admin only and audited."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from domains.admin.models import AdminAuditLog
from domains.analytics import service
from domains.analytics.repository import Sample
from domains.analytics.schemas import InsightName, InsightUnit
from domains.catalog.models import CollectionExclusion
from domains.orders.models import Order, OrderEvent, OrderEventKind, OrderItem, OrderStatus
from domains.payments.models import RefundRequestStatus
from tests.analytics_support import (
    JUNE,
    JUNE_RANGE,
    add_event,
    collection,
    order,
    read,
)
from tests.recommendation_support import make_product, refund

# -- minimum group size -------------------------------------------------------------------


async def test_sales_by_collection_withholds_nine_and_shows_ten(client, db, admin_headers):
    product = await make_product(db)
    summer = await collection(db, "Summer", [product])
    for _ in range(9):
        await order(db, products=[product])

    nine = (await read(client, admin_headers, "sales_by_collection", **JUNE_RANGE)).json()
    assert nine["unit"] == "orders"
    assert nine["items"] == [
        {"group": summer.handle, "month": "2026-06", "count": None, "withheld": True}
    ]

    await order(db, products=[product])
    ten = (await read(client, admin_headers, "sales_by_collection", **JUNE_RANGE)).json()
    assert ten["items"] == [
        {"group": summer.handle, "month": "2026-06", "count": 10, "withheld": False}
    ]


async def test_an_order_in_two_collections_counts_once_in_each(client, db, admin_headers):
    product = await make_product(db)
    first = await collection(db, "Summer", [product])
    second = await collection(db, "Gifts", [product])
    for _ in range(10):
        await order(db, products=[product])

    body = (await read(client, admin_headers, "sales_by_collection", **JUNE_RANGE)).json()
    assert {(r["group"], r["count"]) for r in body["items"]} == {
        (first.handle, 10),
        (second.handle, 10),
    }


async def test_a_smart_collection_counts_what_its_rule_matches_less_exclusions(
    client, db, admin_headers
):
    rule = {"match": "all", "conditions": [{"field": "title", "op": "contains", "value": "mug"}]}
    kept = await make_product(db, "Family mug")
    excluded = await make_product(db, "Holiday mug")
    smart = await collection(db, "Mugs", rule=rule)
    db.add(CollectionExclusion(collection_id=smart.id, product_id=excluded.id))
    await db.flush()
    for _ in range(10):
        await order(db, products=[kept])
    for _ in range(10):
        await order(db, products=[excluded])

    body = (await read(client, admin_headers, "sales_by_collection", **JUNE_RANGE)).json()
    assert body["items"] == [
        {"group": smart.handle, "month": "2026-06", "count": 10, "withheld": False}
    ]


async def test_an_item_whose_variant_was_deleted_is_not_traced_to_a_collection(
    client, db, admin_headers
):
    product = await make_product(db)
    await collection(db, "Summer", [product])
    for _ in range(9):
        await order(db, products=[product])
    orphaned = await order(db, products=[product])
    item = (
        await db.execute(select(OrderItem).where(OrderItem.order_id == orphaned.id))
    ).scalar_one()
    item.variant_id = None
    await db.flush()

    body = (await read(client, admin_headers, "sales_by_collection", **JUNE_RANGE)).json()
    assert body["items"][0]["withheld"] is True


# -- what counts as paid ------------------------------------------------------------------


async def test_only_paid_routed_and_fulfilled_orders_count(client, db, admin_headers):
    product = await make_product(db)
    summer = await collection(db, "Summer", [product])
    for status in (OrderStatus.PAID, OrderStatus.ROUTED, OrderStatus.FULFILLED):
        for _ in range(4):
            await order(db, products=[product], status=status)
    for status in (OrderStatus.CANCELLED, OrderStatus.REFUNDED):
        for _ in range(5):
            await order(db, products=[product], status=status)
    for _ in range(5):
        await order(db, products=[product], status=OrderStatus.PENDING_PAYMENT, paid_events=0)

    sales = (await read(client, admin_headers, "sales_by_collection", **JUNE_RANGE)).json()
    assert sales["items"] == [
        {"group": summer.handle, "month": "2026-06", "count": 12, "withheld": False}
    ]
    countries = (await read(client, admin_headers, "orders_by_country", **JUNE_RANGE)).json()
    assert countries["items"] == [
        {"group": "US", "month": "2026-06", "count": 12, "withheld": False}
    ]


async def test_orders_by_country_groups_by_country_and_month(client, db, admin_headers):
    july = JUNE + timedelta(days=30)
    for _ in range(10):
        await order(db, country="US")
        await order(db, country="GB", paid_at=july)
    for _ in range(3):
        await order(db, country="NG")

    body = (
        await read(client, admin_headers, "orders_by_country", start="2026-06-01", end="2026-07-31")
    ).json()
    assert body["items"] == [
        {"group": "NG", "month": "2026-06", "count": None, "withheld": True},
        {"group": "US", "month": "2026-06", "count": 10, "withheld": False},
        {"group": "GB", "month": "2026-07", "count": 10, "withheld": False},
    ]


# -- refunds ------------------------------------------------------------------------------


async def test_refunds_count_only_approved_requests_with_a_known_reason(client, db, admin_headers):
    reasons = ("defect", "lost", "preference", "cancel_pre_production")
    for reason in reasons:
        for _ in range(10):
            made = await order(db)
            await refund(db, made, 500, reason, decided_at=JUNE)
    made = await order(db)
    await refund(db, made, 500, "defect", decided_at=JUNE, status=RefundRequestStatus.REQUESTED)
    await refund(db, made, 500, "defect", decided_at=JUNE, status=RefundRequestStatus.REJECTED)
    for _ in range(10):
        await refund(db, made, 500, "something_else", decided_at=JUNE)
    await refund(db, made, 500, "defect", decided_at=JUNE - timedelta(days=60))

    body = (await read(client, admin_headers, "refunds_by_reason", **JUNE_RANGE)).json()
    assert body["unit"] == "refunds"
    assert {(r["group"], r["count"]) for r in body["items"]} == {(r, 10) for r in reasons}


# -- day insights -------------------------------------------------------------------------


async def test_ship_days_is_the_median_to_the_first_fulfilled_event(client, db, admin_headers):
    for days in (2, 3, 3, 3, 4, 4, 4, 5, 6, 7):
        made = await order(db, shipped_after=days)
        if days == 4:
            # A later repeat report must not move the measurement.
            await add_event(db, made, OrderEventKind.FULFILLED, JUNE + timedelta(days=12))
    for _ in range(3):
        await order(db, country="CA", shipped_after=2)

    body = (await read(client, admin_headers, "ship_days_by_country", **JUNE_RANGE)).json()
    assert body["unit"] == "days"
    assert body["items"] == [
        {"group": "CA", "month": "2026-06", "count": None, "withheld": True},
        {"group": "US", "month": "2026-06", "count": 4, "withheld": False},
    ]


async def test_ship_days_skips_an_order_first_fulfilled_before_the_range(client, db, admin_headers):
    for _ in range(9):
        await order(db, paid_at=JUNE, shipped_after=3)
    early = await order(db, paid_at=JUNE - timedelta(days=40), shipped_after=2)
    await add_event(db, early, OrderEventKind.FULFILLED, JUNE + timedelta(days=5))

    # Nine in range: the tenth's first report was in April, so it is not this range's.
    body = (await read(client, admin_headers, "ship_days_by_country", **JUNE_RANGE)).json()
    assert [(r["count"], r["withheld"]) for r in body["items"]] == [(None, True)]


async def test_ship_days_for_an_order_paid_before_the_range_uses_its_real_paid_time(
    client, db, admin_headers
):
    for _ in range(10):
        await order(db, paid_at=JUNE - timedelta(days=40), shipped_after=42)

    body = (await read(client, admin_headers, "ship_days_by_country", **JUNE_RANGE)).json()
    assert body["items"] == [{"group": "US", "month": "2026-06", "count": 42, "withheld": False}]


async def test_delivery_days_counts_only_delivered_orders_to_their_first_note(
    client, db, admin_headers
):
    repeated = None
    for days in (4, 5, 5, 5, 6, 6, 6, 7, 8, 9):
        repeated = await order(db, delivered_after=days)
    await add_event(
        db, repeated, OrderEventKind.ADJUSTMENT, JUNE + timedelta(days=15), {"delivered": True}
    )
    await add_event(
        db, repeated, OrderEventKind.ADJUSTMENT, JUNE + timedelta(days=1), {"note": "x"}
    )
    for _ in range(3):
        await order(db, shipped_after=2)  # shipped, never delivered: absent
    for _ in range(3):
        await order(db, country="CA", delivered_after=5)

    body = (await read(client, admin_headers, "delivery_days_by_country", **JUNE_RANGE)).json()
    assert body["items"] == [
        {"group": "CA", "month": "2026-06", "count": None, "withheld": True},
        {"group": "US", "month": "2026-06", "count": 6, "withheld": False},
    ]


async def test_a_repeated_delivered_note_never_moves_the_measurement(client, db, admin_headers):
    for days in (4, 5, 5, 5, 6, 7, 8, 9, 9, 9):
        made = await order(db, delivered_after=days)
        if days == 6:
            await add_event(
                db, made, OrderEventKind.ADJUSTMENT, JUNE + timedelta(days=15), {"delivered": True}
            )

    body = (await read(client, admin_headers, "delivery_days_by_country", **JUNE_RANGE)).json()
    assert [r["count"] for r in body["items"]] == [7]


async def test_delivery_days_skips_an_order_first_delivered_before_the_range(
    client, db, admin_headers
):
    for _ in range(9):
        await order(db, paid_at=JUNE, delivered_after=6)
    early = await order(db, paid_at=JUNE - timedelta(days=40), delivered_after=2)
    await add_event(
        db, early, OrderEventKind.ADJUSTMENT, JUNE + timedelta(days=3), {"delivered": True}
    )

    body = (await read(client, admin_headers, "delivery_days_by_country", **JUNE_RANGE)).json()
    assert [(r["count"], r["withheld"]) for r in body["items"]] == [(None, True)]


# -- the route ----------------------------------------------------------------------------


async def test_the_route_refuses_everyone_but_an_admin_and_audits_only_successful_reads(
    client, db, admin_headers, customer_headers
):
    async def audited() -> int:
        return await db.scalar(
            select(func.count())
            .select_from(AdminAuditLog)
            .where(AdminAuditLog.action == "analytics.insight_read")
        )

    refused = [
        await client.get("/api/v1/admin/analytics/insights/orders_by_country"),
        await client.get(
            "/api/v1/admin/analytics/insights/orders_by_country", headers=customer_headers
        ),
        await read(client, admin_headers, "no_such_insight"),
        await read(
            client, admin_headers, "orders_by_country", start="2025-01-01", end="2026-02-05"
        ),
        await read(
            client, admin_headers, "orders_by_country", start="2026-06-10", end="2026-06-01"
        ),
    ]
    assert [r.status_code for r in refused] == [401, 403, 422, 422, 422]
    assert all("error" in r.json() for r in refused)
    assert await audited() == 0

    ok = await read(client, admin_headers, "orders_by_country", **JUNE_RANGE)
    assert ok.status_code == 200
    assert await audited() == 1
    entry = (
        await db.execute(
            select(AdminAuditLog).where(AdminAuditLog.action == "analytics.insight_read")
        )
    ).scalar_one()
    assert (entry.target_type, entry.target_id) == ("insight", "orders_by_country")


async def test_a_response_never_carries_personal_fields(client, db, admin_headers):
    for _ in range(10):
        await order(db, country="US")

    body = (await read(client, admin_headers, "orders_by_country", **JUNE_RANGE)).json()
    assert set(body) == {"name", "unit", "start", "end", "items"}
    assert set(body["items"][0]) == {"group", "month", "count", "withheld"}
    assert "Pat Example" not in str(body) and "Main St" not in str(body)


async def test_no_range_means_the_last_ninety_days_up_to_today(client, db, admin_headers):
    now = datetime.now(UTC)
    for _ in range(10):
        await order(db, paid_at=now - timedelta(days=10))
    for _ in range(10):
        await order(db, country="GB", paid_at=now - timedelta(days=200))

    body = (await read(client, admin_headers, "orders_by_country")).json()
    assert [(r["group"], r["count"]) for r in body["items"]] == [("US", 10)]
    assert (
        body["end"],
        (datetime.fromisoformat(body["end"]) - datetime.fromisoformat(body["start"])).days,
    ) == (
        now.date().isoformat(),
        89,
    )


async def test_reading_an_insight_changes_no_domain_data(client, db, admin_headers):
    made = await order(db, shipped_after=2, delivered_after=4)

    async def snapshot():
        return (
            await db.scalar(select(func.count()).select_from(OrderEvent)),
            await db.scalar(select(func.count()).select_from(Order)),
            await db.scalar(select(Order.status).where(Order.id == made.id)),
        )

    before = await snapshot()
    for name in InsightName:
        assert (await read(client, admin_headers, name.value, **JUNE_RANGE)).status_code == 200
    assert await snapshot() == before


# -- rules --------------------------------------------------------------------------------


def test_median_days_takes_the_middle_and_rounds_an_even_pair_half_up():
    assert service.median_days([3, 1, 2]) == 2
    assert service.median_days([4, 4]) == 4
    assert service.median_days([4, 5]) == 5
    assert service.median_days([2, 3, 3, 3, 4, 4, 4, 5, 6, 7]) == 4


def test_the_range_defaults_and_is_bounded():
    from datetime import date

    from domains.analytics.errors import InvalidRangeError

    today = date(2026, 6, 30)
    assert service.resolve_range(None, None, today) == (date(2026, 4, 2), today)
    assert service.resolve_range(date(2025, 6, 30), today, today)[0] == date(
        2025, 6, 30
    )  # 366 days
    for start, end in ((date(2025, 6, 29), today), (today, date(2026, 6, 1))):
        try:
            service.resolve_range(start, end, today)
        except InvalidRangeError:
            continue
        raise AssertionError("a bad range was accepted")


def test_every_row_under_ten_is_withheld_whatever_the_unit():
    samples = [Sample("US", JUNE, 3)] * 9
    for unit in (InsightUnit.ORDERS, InsightUnit.DAYS):
        (row,) = service.withhold_small(samples, unit)
        assert (row.count, row.withheld) == (None, True)
    (row,) = service.withhold_small(samples + [Sample("US", JUNE, 3)], InsightUnit.DAYS)
    assert (row.count, row.withheld) == (3, False)
