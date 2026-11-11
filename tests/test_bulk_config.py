"""Bulk order settings, the kind constraint, the quantity ceilings, and what a customer never sees."""

import json
import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from core import config
from core.config import ConfigError
from domains.orders.models import Order
from domains.orders.pricing import PricedLine
from tests.test_bulk_orders import (  # noqa: F401  (the autouse shipping fixture comes too)
    ADMIN,
    _provider_shipping,
    body,
    buyer,
    create,
    event_product,
)


def test_the_defaults_are_the_documented_ones():
    assert config.bulk_min_units() == 20 and config.bulk_max_units() == 1000
    assert config.bulk_retire_after_days() == 7
    assert config.bulk_blocked_print_provider_ids() == frozenset({"99"})
    assert str(config.bulk_cost_tax_percent("US")) == "6"
    assert str(config.bulk_cost_tax_percent("NG")) == "6"  # DEFAULT


def test_the_tax_estimate_is_per_country_with_a_default(monkeypatch):
    monkeypatch.setenv("BULK_COST_TAX_PERCENT", "US:5.5, de:19 ,DEFAULT:8")
    assert str(config.bulk_cost_tax_percent("US")) == "5.5"
    assert str(config.bulk_cost_tax_percent("DE")) == "19"
    assert str(config.bulk_cost_tax_percent("de")) == "19"
    assert str(config.bulk_cost_tax_percent("NG")) == "8"


@pytest.mark.parametrize(
    "value",
    [
        "US:6",
        "US:six,DEFAULT:6",
        "US,DEFAULT:6",
        "US:31,DEFAULT:6",
        "US:-1,DEFAULT:6",
        ":5,DEFAULT:6",
        "US:NaN,DEFAULT:6",
    ],
)
def test_a_bad_tax_estimate_fails_instead_of_becoming_a_default(monkeypatch, value):
    monkeypatch.setenv("BULK_COST_TAX_PERCENT", value)
    with pytest.raises(ConfigError):
        config.bulk_cost_tax_percent("US")


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BULK_MIN_UNITS", "1"),
        ("BULK_MIN_UNITS", "many"),
        ("BULK_MAX_UNITS", "10"),
        ("BULK_MAX_UNITS", "10001"),
        ("BULK_RETIRE_AFTER_DAYS", "0"),
        ("BULK_RETIRE_AFTER_DAYS", "91"),
    ],
)
def test_out_of_range_counts_fail(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    fn = {
        "BULK_MIN_UNITS": config.bulk_min_units,
        "BULK_MAX_UNITS": config.bulk_max_units,
        "BULK_RETIRE_AFTER_DAYS": config.bulk_retire_after_days,
    }[name]
    with pytest.raises(ConfigError):
        fn()


def test_the_ceiling_is_never_below_the_threshold(monkeypatch):
    monkeypatch.setenv("BULK_MIN_UNITS", "500")
    monkeypatch.setenv("BULK_MAX_UNITS", "100")
    assert config.bulk_max_units() == 500


def test_the_blocked_list_can_be_emptied_or_extended(monkeypatch):
    monkeypatch.setenv("BULK_BLOCKED_PRINT_PROVIDER_IDS", "")
    assert config.bulk_blocked_print_provider_ids() == frozenset()
    monkeypatch.setenv("BULK_BLOCKED_PRINT_PROVIDER_IDS", " 99 , 12 ")
    assert config.bulk_blocked_print_provider_ids() == frozenset({"99", "12"})


async def test_an_order_kind_outside_the_two_known_is_refused_by_the_database(db):
    customer_id = (await _customer(db)).id
    db.add(
        Order(
            order_number=f"P-{uuid.uuid4().hex[:8].upper()}",
            customer_id=customer_id,
            idempotency_key=uuid.uuid4().hex,
            total_minor=1,
            provider="test",
            shipping_address={},
            price_breakdown={},
            kind="weird",
        )
    )
    with pytest.raises(IntegrityError):
        await db.flush()


async def _customer(db):
    from tests.recommendation_support import make_customer

    return await make_customer(db)


def test_a_priced_line_may_hold_a_bulk_quantity_but_not_more_than_the_ceiling():
    assert PricedLine(sku="A", quantity=10000, unit_minor=1).quantity == 10000
    with pytest.raises(ValueError):
        PricedLine(sku="A", quantity=10001, unit_minor=1)


async def test_a_cart_still_holds_at_most_99_of_a_line(client, db, admin_headers):
    headers, _ = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    cart = (await client.post("/api/v1/orders/carts", headers=headers)).json()["id"]
    r = await client.post(
        f"/api/v1/orders/carts/{cart}/items",
        json={"variant_id": vid, "quantity": 100},
        headers=headers,
    )
    assert r.status_code == 422


async def test_nothing_a_customer_can_read_carries_the_pricing_record(client, db, admin_headers):
    headers, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    created = (await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))).json()
    surfaces = {
        "detail": await client.get(f"/api/v1/orders/{created['id']}", headers=headers),
        "list": await client.get("/api/v1/orders", headers=headers),
        "export": await client.post(
            "/api/v1/customers/me/export", json={"password": "correct-horse-12"}, headers=headers
        ),
    }
    for name, response in surfaces.items():
        assert response.status_code == 200, name
        text = response.text.lower()
        for secret in (
            "bulk_meta",
            "cost_unit",
            "min_items",
            "tax_allowance",
            "print_provider",
            "printify",
            "created_by",
            "provider_usd_minor",
            "shipping_quote",
            "admin:",
        ):
            assert secret not in text, (name, secret)
    assert json.loads(surfaces["detail"].text)["kind"] == "bulk"


async def test_the_events_a_buyer_sees_hide_the_internal_note(client, db, admin_headers):
    headers, cid = await buyer(client)
    (vid,) = await event_product(client, db, admin_headers)
    created = (await create(client, admin_headers, body(cid, [(vid, 20, 2500)]))).json()
    mine = (await client.get(f"/api/v1/orders/{created['id']}", headers=headers)).json()
    assert [e["kind"] for e in mine["events"]] == ["created"]
    assert mine["events"][0]["actor"] == "staff" and mine["events"][0]["meta"] == {}
    detail = (await client.get(f"{ADMIN}/orders/{created['id']}", headers=admin_headers)).json()
    assert [e["kind"] for e in detail["events"]] == ["created", "adjustment"]
