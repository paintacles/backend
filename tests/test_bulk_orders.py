"""Admin-created bulk and event orders: the quote and its floor, the create, the rules a bulk
order must meet, and what the buyer and the admin are shown.

Shipping is the in-memory adapter's quote (TestAdapter.quote_minor). With 2020 charged by the
provider and the 20 percent markup, the buyer pays 2424. A 20 unit order with a cost of 1913 each
has a floor of 38260 + 2020 + 2296 (6 percent tax on the cost, rounded up) = 42576, so its items
must total at least 42576 - 2424 = 40152."""

import uuid

import pytest
from sqlalchemy import func, select

from domains.catalog.models import Variant
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.inventory import service as inventory_service
from domains.inventory.schemas import LevelSnapshot
from domains.orders import bulk
from domains.orders.models import Order, OrderEvent
from tests.support import map_variant, register

ADMIN = "/api/v1/admin"
COST = 1913
REGULAR = 2999
PROVIDER_SHIPPING = 2020
CHARGED_SHIPPING = 2424  # 2020 plus 20 percent, rounded up
US = {
    "first_name": "Ada",
    "last_name": "Obi",
    "line1": "1 Main St",
    "city": "Austin",
    "province": "TX",
    "country": "US",
    "postal_code": "73301",
}


@pytest.fixture(autouse=True)
def _provider_shipping():
    TestAdapter.reset_shipping()
    TestAdapter.quote_minor = PROVIDER_SHIPPING
    yield
    TestAdapter.reset_shipping()


async def buyer(client) -> tuple[dict, str]:
    headers = await register(client, "buyer")
    me = (await client.get("/api/v1/customers/me", headers=headers)).json()
    return headers, me["id"]


async def event_product(
    client,
    db,
    admin,
    *,
    variants: int = 1,
    cost: int | None = COST,
    price: int = REGULAR,
    provider_id: int | str | None = 7,
    provider: str = "printify",
) -> list[str]:
    """A DRAFT product with `variants` variants, each with a catalog cost, mapped to a print
    provider. Returns the variant ids."""
    key = uuid.uuid4().hex[:8]
    r = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": f"event-{key}",
            "title": "Reunion Tee",
            "variants": [
                {"sku": f"E-{key}-{i}", "title": f"V{i}", "price_minor": price, "position": i}
                for i in range(variants)
            ],
        },
        headers=admin,
    )
    assert r.status_code == 201, r.text[:300]
    ids = [v["id"] for v in r.json()["variants"]]
    # Stock at the provider, as the availability sweep records for an imported product: without
    # it the order's routing rationale reads "no provider holds stock" and waits for a person.
    await inventory_service.ensure_locations(db)
    await inventory_service.sync_levels(
        db,
        "printify",
        [LevelSnapshot(sku=v["sku"], quantity=50) for v in r.json()["variants"]],
    )
    for vid in ids:
        row = await db.get(Variant, uuid.UUID(vid))
        if cost is not None:
            row.attributes = {**row.attributes, "cost_minor": cost}
        await db.flush()
        refs = {"print_provider_id": provider_id} if provider_id is not None else {}
        await map_variant(
            client,
            admin,
            vid,
            provider=provider,
            provider_refs=refs,
            print_files={"urls": ["https://files.example.com/design.png"]},
        )
    return ids


def body(customer_id: str, lines: list[tuple[str, int, int | None]], **extra) -> dict:
    return {
        "customer_id": customer_id,
        "lines": [
            {"variant_id": v, "quantity": q, **({"unit_price_usd_minor": p} if p else {})}
            for v, q, p in lines
        ],
        "shipping_address": US,
        "currency": "USD",
        **extra,
    }


async def create(client, admin, payload: dict, key: str | None = None):
    return await client.post(
        f"{ADMIN}/orders/bulk",
        json=payload,
        headers={**admin, "Idempotency-Key": key or uuid.uuid4().hex},
    )


# -- the quote ------------------------------------------------------------------------------


async def test_the_quote_shows_the_floor_and_writes_nothing(client, db, admin_headers):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    before = await db.scalar(select(func.count()).select_from(Order))
    r = await client.post(
        f"{ADMIN}/orders/bulk/quote",
        json=body(cid, [(vid, 20, 2500)]),
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text[:300]
    q = r.json()
    assert q["kind"] == "bulk" and q["shipping_source"] == "live"
    assert q["subtotal_minor"] == 50000 and q["shipping_minor"] == CHARGED_SHIPPING
    assert q["total_minor"] == 52424 and q["tax_minor"] == 0
    assert q["regular_subtotal_minor"] == 59980 and q["you_save_minor"] == 9980
    assert q["floor"] == {
        "cost_usd_minor": 38260,
        "provider_shipping_usd_minor": 2020,
        "tax_allowance_usd_minor": 2296,
        "total_usd_minor": 42576,
        "shipping_charged_usd_minor": 2424,
        "min_items_usd_minor": 40152,
        "headroom_usd_minor": 9848,
    }
    line = q["lines"][0]
    assert line["cost_unit_usd_minor"] == COST and line["regular_unit_usd_minor"] == REGULAR
    assert line["set_unit_usd_minor"] == 2500 and line["line_total_minor"] == 50000
    assert q["expectation"] == {"shipping_discount_expected": True, "product_discount": "unknown"}
    assert await db.scalar(select(func.count()).select_from(Order)) == before


async def test_a_line_without_a_price_is_quoted_at_its_regular_price(client, db, admin_headers):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await client.post(
        f"{ADMIN}/orders/bulk/quote", json=body(cid, [(vid, 20, None)]), headers=admin_headers
    )
    assert r.status_code == 200
    assert r.json()["subtotal_minor"] == 20 * REGULAR and r.json()["you_save_minor"] == 0


@pytest.mark.parametrize(("country", "expected"), [("US", True), ("DE", True), ("NG", False)])
async def test_the_shipping_discount_is_expected_only_where_the_provider_offers_it(
    client, db, admin_headers, country, expected
):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    address = {
        "US": US,
        "DE": {**US, "country": "DE", "province": None, "postal_code": "10115", "city": "Berlin"},
        "NG": {**US, "country": "NG", "province": "Lagos", "postal_code": "100001"},
    }[country]
    payload = {**body(cid, [(vid, 20, 2500)]), "shipping_address": address}
    r = await client.post(f"{ADMIN}/orders/bulk/quote", json=payload, headers=admin_headers)
    assert r.status_code == 200, r.text[:300]
    assert r.json()["expectation"]["shipping_discount_expected"] is expected
    assert r.json()["shipping_minor"] == CHARGED_SHIPPING


async def test_a_non_admin_cannot_use_the_builder(client, db, admin_headers):
    _, cid = await buyer(client)
    headers = await register(client, "plain")
    r = await client.post(f"{ADMIN}/orders/bulk/quote", json=body(cid, []), headers=headers)
    assert r.status_code in (401, 403)


# -- create ---------------------------------------------------------------------------------


async def test_create_returns_the_pay_link_and_the_buyer_sees_their_saving(
    client, db, admin_headers
):
    bh, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))
    assert r.status_code == 201, r.text[:300]
    created = r.json()
    assert created["kind"] == "bulk" and created["status"] == "pending_payment"
    assert created["total_minor"] == 52424 and created["customer_id"] == cid
    assert created["pay_url"] == bulk.order_pay_url(uuid.UUID(created["id"]))
    assert created["pay_url"].endswith(f"/orders/{created['id']}")

    mine = (await client.get(f"/api/v1/orders/{created['id']}", headers=bh)).json()
    assert mine["kind"] == "bulk" and mine["total_minor"] == 52424
    assert mine["bulk"] == {"regular_subtotal_minor": 59980, "you_save_minor": 9980}
    text = str(mine).lower()
    for secret in (
        "bulk_meta",
        "cost_minor",
        "floor",
        "printify",
        "print_provider",
        "provider_usd",
    ):
        assert secret not in text


async def test_a_saving_is_not_shown_when_the_price_is_at_or_above_regular(
    client, db, admin_headers
):
    bh, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await create(client, admin_headers, body(cid, [(vid, 20, REGULAR)]))
    mine = (await client.get(f"/api/v1/orders/{r.json()['id']}", headers=bh)).json()
    assert mine["kind"] == "bulk" and mine["bulk"] is None


async def test_the_order_is_priced_from_the_server_and_frozen(client, db, admin_headers):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))
    order = await db.get(Order, uuid.UUID(r.json()["id"]))
    assert order.kind == "bulk" and order.bulk_regular_subtotal_minor == 59980
    assert order.total_minor == 52424 and order.total_usd_minor == 52424
    assert order.provider == "printify"
    await db.refresh(order, attribute_names=["items"])
    (item,) = order.items
    assert (item.quantity, item.unit_minor, item.cost_minor) == (20, 2500, COST)
    meta = order.bulk_meta
    assert meta["floor"]["min_items_usd_minor"] == 40152
    assert meta["print_provider_id"] == "7" and meta["expect_shipping_discount"] is True
    assert meta["tax_estimate_percent"] == "6" and meta["shipping_source"] == "live"
    assert meta["threshold"] == 20 and meta["created_by"].startswith("admin:")
    assert meta["set_unit_usd_minor"] == {item.sku: 2500}
    assert len(meta["variant_ids"]) == 1 and len(meta["product_ids"]) == 1


async def test_create_needs_an_idempotency_key(client, db, admin_headers):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await client.post(
        f"{ADMIN}/orders/bulk", json=body(cid, [(vid, 20, 2500)]), headers=admin_headers
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_required"


async def test_a_replayed_key_returns_the_same_order_and_writes_nothing_more(
    client, db, admin_headers
):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    payload = body(cid, [(vid, 20, 2500)])
    first = await create(client, admin_headers, payload, key="same-key-1")
    again = await create(client, admin_headers, payload, key="same-key-1")
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    oid = uuid.UUID(first.json()["id"])
    created_events = await db.scalar(
        select(func.count()).select_from(OrderEvent).where(OrderEvent.order_id == oid)
    )
    assert created_events == 2  # created plus the hidden bulk note, once
    from domains.ops.models import TaskOutbox

    ready = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.dedupe_key.like(f"%{oid}:bulk-ready%"))
            )
        )
        .scalars()
        .all()
    )
    assert len(ready) == 1


async def test_notify_buyer_false_sends_no_email(client, db, admin_headers):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await create(client, admin_headers, body(cid, [(vid, 20, 2500)], notify_buyer=False))
    from domains.ops.models import TaskOutbox

    oid = r.json()["id"]
    found = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.dedupe_key.like(f"%{oid}:bulk-ready%"))
            )
        )
        .scalars()
        .all()
    )
    assert found == []


# -- the floor ------------------------------------------------------------------------------


async def test_items_one_unit_under_the_floor_are_refused_and_exactly_on_it_are_accepted(
    client, db, admin_headers
):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    # 19 units at 2000 plus one at 2152 is exactly 40152: the least the items may total.
    (vid2,) = await event_product(client, db, admin_headers)
    under = await create(client, admin_headers, body(cid, [(vid, 19, 2000), (vid2, 1, 2151)]))
    assert under.status_code == 422, under.text[:300]
    err = under.json()["error"]
    assert err["code"] == "price_below_floor"
    assert err["meta"] == {"floor_minor": 40152, "items_minor": 40151}
    exact = await create(client, admin_headers, body(cid, [(vid, 19, 2000), (vid2, 1, 2152)]))
    assert exact.status_code == 201, exact.text[:300]


async def test_a_cheap_line_may_be_offset_by_a_dearer_one(client, db, admin_headers):
    _, cid = await buyer(client)
    cheap, dear = await event_product(client, db, admin_headers, variants=2)
    # One line below its own cost, the other far above: the order as a whole clears the floor.
    r = await create(client, admin_headers, body(cid, [(cheap, 10, 1500), (dear, 10, 3000)]))
    assert r.status_code == 201, r.text[:300]


async def test_the_items_must_beat_the_cost_even_when_shipping_would_cover_the_rest(
    client, db, admin_headers
):
    _, cid = await buyer(client)
    TestAdapter.quote_minor = 100_000  # shipping alone dwarfs the cost
    (vid,) = await event_product(client, db, admin_headers)
    r = await create(client, admin_headers, body(cid, [(vid, 20, COST)]))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "price_below_floor"
    assert r.json()["error"]["meta"]["floor_minor"] == 20 * COST + 1


async def test_an_unknown_cost_fails_closed(client, db, admin_headers):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers, cost=None)
    r = await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))
    assert r.status_code == 422 and r.json()["error"]["code"] == "cost_unknown"
    q = await client.post(
        f"{ADMIN}/orders/bulk/quote", json=body(cid, [(vid, 20, 2500)]), headers=admin_headers
    )
    assert q.status_code == 422 and q.json()["error"]["code"] == "cost_unknown"


async def test_a_destination_without_a_tax_entry_uses_the_default(client, db, admin_headers):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    address = {**US, "country": "GB", "province": None, "postal_code": "SW1A 1AA", "city": "London"}
    payload = {**body(cid, [(vid, 20, 2500)]), "shipping_address": address}
    r = await client.post(f"{ADMIN}/orders/bulk/quote", json=payload, headers=admin_headers)
    assert r.status_code == 200, r.text[:300]
    assert r.json()["floor"]["tax_allowance_usd_minor"] == 2296  # DEFAULT is 6 percent too


async def test_the_floor_follows_a_configured_tax_percentage(
    client, db, admin_headers, monkeypatch
):
    monkeypatch.setenv("BULK_COST_TAX_PERCENT", "US:10,DEFAULT:6")
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await client.post(
        f"{ADMIN}/orders/bulk/quote", json=body(cid, [(vid, 20, 2500)]), headers=admin_headers
    )
    assert r.json()["floor"]["tax_allowance_usd_minor"] == 3826  # 38260 x 10 percent


# -- kind and the bulk rules ----------------------------------------------------------------


@pytest.mark.parametrize(("units", "kind"), [(19, "standard"), (20, "bulk")])
async def test_twenty_units_make_a_bulk_order(client, db, admin_headers, units, kind):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await create(client, admin_headers, body(cid, [(vid, units, 3500)]))
    assert r.status_code == 201, r.text[:300]
    assert r.json()["kind"] == kind


async def test_more_than_the_ceiling_is_refused(client, db, admin_headers, monkeypatch):
    monkeypatch.setenv("BULK_MAX_UNITS", "50")
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await create(client, admin_headers, body(cid, [(vid, 51, 3500)]))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "bulk_quantity"
    assert r.json()["error"]["meta"] == {"min": 20, "max": 50}


async def test_a_standard_order_skips_the_bulk_rules_but_not_the_floor(client, db, admin_headers):
    _, cid = await buyer(client)
    # Printify Choice and no print provider at all would stop a bulk order, not a small one.
    (blocked,) = await event_product(client, db, admin_headers, provider_id=99)
    r = await create(client, admin_headers, body(cid, [(blocked, 2, 3500)]))
    assert r.status_code == 201 and r.json()["kind"] == "standard"
    (unknown,) = await event_product(client, db, admin_headers, provider_id=None)
    r = await create(client, admin_headers, body(cid, [(unknown, 2, 3500)]))
    assert r.status_code == 201
    below = await create(client, admin_headers, body(cid, [(blocked, 2, 1000)]))
    assert below.status_code == 422 and below.json()["error"]["code"] == "price_below_floor"


async def test_a_bulk_order_needs_one_unblocked_print_provider(client, db, admin_headers):
    _, cid = await buyer(client)
    (a,) = await event_product(client, db, admin_headers, provider_id=7)
    (b,) = await event_product(client, db, admin_headers, provider_id=8)
    mixed = await create(client, admin_headers, body(cid, [(a, 10, 3500), (b, 10, 3500)]))
    assert mixed.status_code == 422 and mixed.json()["error"]["code"] == "mixed_print_providers"

    (unknown,) = await event_product(client, db, admin_headers, provider_id=None)
    r = await create(client, admin_headers, body(cid, [(unknown, 20, 3500)]))
    assert r.status_code == 422 and r.json()["error"]["code"] == "print_provider_unknown"

    (choice,) = await event_product(client, db, admin_headers, provider_id=99)
    r = await create(client, admin_headers, body(cid, [(choice, 20, 3500)]))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "print_provider_blocked"
    assert r.json()["error"]["meta"] == {"print_provider_id": "99"}

    (as_string,) = await event_product(client, db, admin_headers, provider_id="99")
    r = await create(client, admin_headers, body(cid, [(as_string, 20, 3500)]))
    assert r.json()["error"]["code"] == "print_provider_blocked"  # an id is the same as text


async def test_two_products_from_one_provider_may_share_an_order(client, db, admin_headers):
    _, cid = await buyer(client)
    (a,) = await event_product(client, db, admin_headers, provider_id=7)
    (b,) = await event_product(client, db, admin_headers, provider_id=7)
    r = await create(client, admin_headers, body(cid, [(a, 10, 3500), (b, 10, 3500)]))
    assert r.status_code == 201 and r.json()["kind"] == "bulk"
    meta = (await db.get(Order, uuid.UUID(r.json()["id"]))).bulk_meta
    assert len(meta["product_ids"]) == 2 and len(meta["variant_ids"]) == 2


async def test_the_blocked_list_is_configurable(client, db, admin_headers, monkeypatch):
    monkeypatch.setenv("BULK_BLOCKED_PRINT_PROVIDER_IDS", "99, 7")
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers, provider_id=7)
    r = await create(client, admin_headers, body(cid, [(vid, 20, 3500)]))
    assert r.json()["error"]["code"] == "print_provider_blocked"


async def test_a_bulk_order_must_come_from_printify(client, db, admin_headers, monkeypatch):
    monkeypatch.setattr(bulk, "choose_provider", lambda skus, availability: ("printful", "test"))
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers, provider="printful")
    r = await create(client, admin_headers, body(cid, [(vid, 20, 3500)]))
    assert r.status_code == 422 and r.json()["error"]["code"] == "bulk_requires_printify"


# -- shipping -------------------------------------------------------------------------------


async def test_a_bulk_order_is_refused_when_shipping_fell_back_to_saved_rates(
    client, db, admin_headers, monkeypatch
):
    from datetime import UTC, datetime

    from domains.fulfillment.shipping import ShippingCost
    from domains.orders import service as orders_service

    sources = iter(["saved_rates", "live", "recent"])

    async def fake(db_, provider, lines, dest, now):
        return ShippingCost(
            usd_minor=PROVIDER_SHIPPING, source=next(sources), rule="t", quoted_at=datetime.now(UTC)
        )

    monkeypatch.setattr(orders_service, "shipping_for", fake)
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    refused = await create(client, admin_headers, body(cid, [(vid, 20, 3500)]))
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "shipping_quote_not_live"
    assert refused.json()["error"]["meta"] == {"source": "saved_rates"}
    assert (await create(client, admin_headers, body(cid, [(vid, 20, 3500)]))).status_code == 201
    assert (await create(client, admin_headers, body(cid, [(vid, 20, 3500)]))).status_code == 201

    # A small order on saved rates is fine: they carry no bulk discount to lose.
    monkeypatch.setattr(
        orders_service,
        "shipping_for",
        lambda *a, **k: _saved(),
    )
    small = await create(client, admin_headers, body(cid, [(vid, 2, 3500)]))
    assert small.status_code == 201


async def _saved():
    from datetime import UTC, datetime

    from domains.fulfillment.shipping import ShippingCost

    return ShippingCost(
        usd_minor=PROVIDER_SHIPPING, source="saved_rates", rule="t", quoted_at=datetime.now(UTC)
    )


async def test_the_quote_reports_saved_rates_so_the_admin_can_retry(
    client, db, admin_headers, monkeypatch
):
    from domains.orders import service as orders_service

    monkeypatch.setattr(orders_service, "shipping_for", lambda *a, **k: _saved())
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await client.post(
        f"{ADMIN}/orders/bulk/quote", json=body(cid, [(vid, 20, 3500)]), headers=admin_headers
    )
    assert r.status_code == 200 and r.json()["shipping_source"] == "saved_rates"


async def test_free_shipping_never_applies_to_a_bulk_order(client, db, admin_headers, monkeypatch):
    monkeypatch.setenv("FREE_SHIPPING_AT_USD_MINOR", "100")
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    r = await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))
    assert r.status_code == 201 and r.json()["total_minor"] == 52424  # shipping still charged


# -- who and what -----------------------------------------------------------------------------


async def test_the_buyer_and_the_variants_must_exist(client, db, admin_headers):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    gone = await create(client, admin_headers, body(str(uuid.uuid4()), [(vid, 20, 2500)]))
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "customer_not_found"
    missing = await create(client, admin_headers, body(cid, [(str(uuid.uuid4()), 20, 2500)]))
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "variant_not_found"
    bad = await create(
        client, admin_headers, {**body(cid, [(vid, 20, 2500)]), "address_id": str(uuid.uuid4())}
    )
    assert bad.status_code == 422  # exactly one of address_id and shipping_address


async def test_a_draft_product_can_be_ordered_in_bulk_but_not_from_a_cart(
    client, db, admin_headers
):
    bh, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    cart = (await client.post("/api/v1/orders/carts", headers=bh)).json()["id"]
    r = await client.post(
        f"/api/v1/orders/carts/{cart}/items", json={"variant_id": vid, "quantity": 1}, headers=bh
    )
    assert r.status_code == 409 and r.json()["error"]["meta"]["reason"] == "not_active"
    assert (await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))).status_code == 201
    listed = await client.get("/api/v1/catalog/products")
    assert listed.status_code == 200
    assert "Reunion Tee" not in listed.text


async def test_an_archived_product_is_refused(client, db, admin_headers):
    from domains.catalog.models import Product, ProductStatus

    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    variant = await db.get(Variant, uuid.UUID(vid))
    (await db.get(Product, variant.product_id)).status = ProductStatus.ARCHIVED
    await db.flush()
    r = await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))
    assert r.status_code == 422 and r.json()["error"]["code"] == "product_archived"


async def test_duplicate_variants_and_missing_prices_are_refused(client, db, admin_headers):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    dup = await create(client, admin_headers, body(cid, [(vid, 10, 2500), (vid, 10, 2500)]))
    assert dup.status_code == 422
    unpriced = await create(client, admin_headers, body(cid, [(vid, 20, None)]))
    assert unpriced.status_code == 422


# -- the admin's view ---------------------------------------------------------------------------


async def test_the_admin_sees_the_tag_the_floor_and_the_pay_link_while_unpaid(
    client, db, admin_headers
):
    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    created = (await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))).json()
    detail = (await client.get(f"{ADMIN}/orders/{created['id']}", headers=admin_headers)).json()
    assert detail["kind"] == "bulk"
    info = detail["bulk"]
    assert info["floor"]["min_items_usd_minor"] == 40152 and info["print_provider_id"] == "7"
    assert info["pay_url"] == created["pay_url"] and info["shipping_source"] == "live"
    assert info["retire_on"] is None and info["retired_at"] is None
    assert info["observed"] is None and info["offline_payment"] is None
    assert info["regular_unit_usd_minor"] and info["set_unit_usd_minor"]

    listed = (await client.get(f"{ADMIN}/orders?kind=bulk", headers=admin_headers)).json()
    assert [o["id"] for o in listed["items"]] == [created["id"]]
    assert listed["items"][0]["kind"] == "bulk"
    standard = (await client.get(f"{ADMIN}/orders?kind=standard", headers=admin_headers)).json()
    assert created["id"] not in [o["id"] for o in standard["items"]]
    bad = await client.get(f"{ADMIN}/orders?kind=weird", headers=admin_headers)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_kind"


async def test_an_admin_created_order_cannot_be_repriced_but_a_retail_order_can(
    client, db, admin_headers
):
    from tests.support import make_order

    _, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    created = (await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))).json()
    ask = {"new_total_minor": 100, "reason": "trying to go under the floor", "confirmed": True}
    r = await client.post(
        f"{ADMIN}/orders/{created['id']}/override-total", json=ask, headers=admin_headers
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "override_not_allowed"
    assert (await db.get(Order, uuid.UUID(created["id"]))).total_minor == 52424

    retail_headers = await register(client, "retail")
    retail = await make_order(client, retail_headers, admin_headers)
    ok = await client.post(
        f"{ADMIN}/orders/{retail['id']}/override-total", json=ask, headers=admin_headers
    )
    assert ok.status_code == 200, ok.text[:300]
