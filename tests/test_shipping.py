"""Shipping price: live Printify quote, remembered answer, saved-rates fallback, rate sync,
and the check against what Printify charged."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx2
import pytest
from sqlalchemy import select

from domains.fulfillment import repository, shipping
from domains.fulfillment.adapters.printify import PrintifyAdapter
from domains.fulfillment.errors import DestinationNotServedError, ShippingUnavailableError
from domains.ops.models import DeadLetter
from shared.providers import (
    FulfillmentLine,
    ProviderError,
    ProviderLineUnmapped,
    ProviderRateLimited,
    Recipient,
    ShippingDestinationRejected,
    ShippingQuote,
    ShippingUnreachable,
)

NOW = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
REFS = {"product_id": "p1", "blueprint_id": 9, "print_provider_id": 5}
DOC_EXAMPLE = {
    "handling_time": {"value": 10, "unit": "day"},
    "profiles": [
        {
            "variant_ids": [1, 2],
            "first_item": {"currency": "USD", "cost": 1000},
            "additional_items": {"currency": "USD", "cost": 500},
            "countries": ["US"],
        },
        {
            "variant_ids": [1, 2],
            "first_item": {"currency": "USD", "cost": 1500},
            "additional_items": {"currency": "USD", "cost": 800},
            "countries": ["REST_OF_THE_WORLD"],
        },
    ],
}


def _line(variant=1, qty=1, refs=None, sku="S"):
    return FulfillmentLine(
        sku=sku,
        quantity=qty,
        provider_variant_id=str(variant),
        provider_refs=REFS if refs is None else refs,
    )


def _to(country="US"):
    return Recipient(name="A B", address1="1 St", city="X", postal_code="1", country=country)


class _Adapter:
    name = "printify"

    def __init__(self):
        self.calls = 0
        self.result: object = ShippingQuote(amount_minor=700)

    async def quote_shipping(self, lines, recipient, timeout):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


async def _save(db, synced_at=NOW, blueprint=9, provider=5, doc=DOC_EXAMPLE):
    await repository.replace_shipping_profiles(
        db, "printify", blueprint, provider, PrintifyAdapter.parse_shipping_profiles(doc), synced_at
    )


# -- the documented rate sheet -------------------------------------------------------------


def test_parse_the_documented_profile_response():
    parsed = PrintifyAdapter.parse_shipping_profiles(DOC_EXAMPLE)
    assert parsed.handling_days == 10 and len(parsed.profiles) == 2
    assert parsed.profiles[0].first_item_minor == 1000 and parsed.profiles[0].countries == ["US"]
    assert parsed.profiles[1].countries == ["REST_OF_THE_WORLD"]


@pytest.mark.parametrize(
    "doc",
    [
        {},
        {"profiles": "x"},
        {"profiles": [{"variant_ids": [1]}]},
        {
            "profiles": [
                {
                    "variant_ids": [1],
                    "first_item": {"currency": "EUR", "cost": 1},
                    "additional_items": {"currency": "EUR", "cost": 1},
                    "countries": ["US"],
                }
            ]
        },
        [],
    ],
)
def test_malformed_or_non_usd_profiles_are_refused(doc):
    with pytest.raises(ProviderError):
        PrintifyAdapter.parse_shipping_profiles(doc)


# -- saved rates (the fallback) ------------------------------------------------------------


async def test_saved_rates_price_the_cart_deterministically(db):
    await _save(db)
    one = await shipping.quote_from_saved_rates(db, [_line(1, 1)], "US", NOW)
    three = await shipping.quote_from_saved_rates(db, [_line(1, 3)], "US", NOW)
    world = await shipping.quote_from_saved_rates(db, [_line(1, 1)], "GH", NOW)
    assert (one.usd_minor, three.usd_minor, world.usd_minor) == (1000, 2000, 1500)
    assert one.source == "saved_rates" and "US" in one.rule and one.production_days == 10
    again = await shipping.quote_from_saved_rates(db, [_line(1, 3)], "US", NOW)
    assert again == three


async def test_saved_rates_sum_the_groups_and_never_undercharge(db):
    await _save(db)
    await _save(db, blueprint=11, provider=7)
    other = {"product_id": "p2", "blueprint_id": 11, "print_provider_id": 7}
    cost = await shipping.quote_from_saved_rates(
        db, [_line(1, 1), _line(2, 2, other, "S2")], "US", NOW
    )
    assert cost.usd_minor == 1000 + (1000 + 500)  # each group pays its own first item


async def test_saved_rates_fail_closed(db):
    with pytest.raises(ShippingUnavailableError):
        await shipping.quote_from_saved_rates(db, [_line()], "US", NOW)  # nothing saved
    await _save(db, synced_at=NOW - timedelta(hours=73))
    with pytest.raises(ShippingUnavailableError):
        await shipping.quote_from_saved_rates(db, [_line()], "US", NOW)  # too old
    await _save(db)
    with pytest.raises(ShippingUnavailableError):
        await shipping.quote_from_saved_rates(db, [_line(refs={})], "US", NOW)  # no refs
    with pytest.raises(DestinationNotServedError):
        await shipping.quote_from_saved_rates(db, [_line(variant=99)], "US", NOW)  # unknown variant


# -- live, remembered, fallback ------------------------------------------------------------


async def test_live_then_remembered(db):
    adapter = _Adapter()
    first = await shipping.resolve_shipping_usd(db, adapter, [_line()], _to(), NOW)
    again = await shipping.resolve_shipping_usd(
        db, adapter, [_line()], _to(), NOW + timedelta(seconds=60)
    )
    later = await shipping.resolve_shipping_usd(
        db, adapter, [_line()], _to(), NOW + timedelta(seconds=301)
    )
    assert (first.source, again.source, later.source) == ("live", "recent", "live")
    assert first.usd_minor == again.usd_minor == later.usd_minor == 700
    assert adapter.calls == 2
    other = await shipping.resolve_shipping_usd(db, adapter, [_line(qty=2)], _to(), NOW)
    assert other.source == "live"  # a different cart is a different question


async def test_unreachable_provider_falls_back_to_fresh_saved_rates(db):
    await _save(db)
    for error in (ShippingUnreachable("timeout"), ProviderRateLimited(5)):
        shipping.clear_cache()
        adapter = _Adapter()
        adapter.result = error
        cost = await shipping.resolve_shipping_usd(db, adapter, [_line(1, 2)], _to(), NOW)
        assert cost.source == "saved_rates" and cost.usd_minor == 1500


async def test_unreachable_provider_and_no_fresh_rates_is_an_error_not_a_guess(db):
    adapter = _Adapter()
    adapter.result = ShippingUnreachable("down")
    with pytest.raises(ShippingUnavailableError):
        await shipping.resolve_shipping_usd(db, adapter, [_line()], _to(), NOW)
    await _save(db, synced_at=NOW - timedelta(days=10))
    with pytest.raises(ShippingUnavailableError):
        await shipping.resolve_shipping_usd(db, adapter, [_line()], _to(), NOW)


async def test_a_refused_destination_is_final_and_alerts_an_operator(db):
    await _save(db)  # fresh saved rates exist, and must NOT be used
    adapter = _Adapter()
    adapter.result = ShippingDestinationRejected("422")
    with pytest.raises(DestinationNotServedError):
        await shipping.resolve_shipping_usd(db, adapter, [_line()], _to("GH"), NOW)
    (letter,) = (await db.execute(select(DeadLetter))).scalars().all()
    assert letter.task_name == "shipping.quote_rejected"


async def test_an_unmapped_line_or_a_provider_that_cannot_quote_is_unavailable(db):
    adapter = _Adapter()
    adapter.result = ProviderLineUnmapped("S", "no product_id")
    with pytest.raises(ShippingUnavailableError):
        await shipping.resolve_shipping_usd(db, adapter, [_line()], _to(), NOW)
    with pytest.raises(ShippingUnavailableError):
        await shipping.resolve_shipping_usd(
            db, SimpleNamespace(name="printful"), [_line()], _to(), NOW
        )


# -- the Printify adapter ------------------------------------------------------------------


class _Client:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.sent = response, error, None

    async def post(self, url, json=None, timeout=None):
        self.sent = (url, json, timeout)
        if self.error:
            raise self.error
        return self.response


def _adapter(client):
    adapter = PrintifyAdapter("tok", "shop1")
    adapter._client = client
    return adapter


def _resp(status, body=None):
    return (
        httpx2.Response(status, json=body)
        if body is not None
        else httpx2.Response(status, content=b"nope")
    )


async def test_adapter_quote_uses_the_documented_request_and_reads_standard():
    client = _Client(_resp(200, {"standard": 1000, "express": 5000, "economy": 399}))
    quote = await _adapter(client).quote_shipping([_line(17887, 2)], _to("BE"), 3.0)
    assert quote.amount_minor == 1000 and quote.currency == "USD"
    url, body, timeout = client.sent
    assert url == "/shops/shop1/orders/shipping.json"
    assert body["line_items"] == [{"product_id": "p1", "variant_id": 17887, "quantity": 2}]
    assert body["address_to"]["country"] == "BE" and timeout.read == 3.0


@pytest.mark.parametrize(
    ("client", "expected"),
    [
        (_Client(error=httpx2.ReadTimeout("slow")), ShippingUnreachable),
        (_Client(_resp(503, {})), ShippingUnreachable),
        (_Client(_resp(429, {})), ShippingUnreachable),
        (_Client(_resp(401, {})), ShippingUnreachable),
        (_Client(_resp(200, {"express": 1})), ShippingUnreachable),
        (_Client(_resp(200, {"standard": -5})), ShippingUnreachable),
        (_Client(_resp(200)), ShippingUnreachable),
        (_Client(_resp(422, {"errors": "bad"})), ShippingDestinationRejected),
        (_Client(_resp(400, {})), ShippingDestinationRejected),
    ],
)
async def test_adapter_quote_failure_mapping(client, expected):
    with pytest.raises(expected):
        await _adapter(client).quote_shipping([_line()], _to(), 3.0)


async def test_adapter_quote_refuses_lines_without_a_product():
    with pytest.raises(ProviderLineUnmapped):
        await _adapter(_Client(_resp(200, {"standard": 1}))).quote_shipping(
            [_line(refs={})], _to(), 3.0
        )


# -- keeping saved rates current -----------------------------------------------------------


class _Fetcher:
    def __init__(self):
        self.calls, self.fail, self.limited = [], set(), set()

    async def fetch_shipping_profiles(self, blueprint, provider):
        self.calls.append((blueprint, provider))
        if (blueprint, provider) in self.limited:
            raise ProviderRateLimited(5)
        if (blueprint, provider) in self.fail:
            raise ProviderError("boom")
        return PrintifyAdapter.parse_shipping_profiles(DOC_EXAMPLE)


async def _printify_maps(db, pairs):
    from domains.catalog.models import Product, Variant
    from domains.fulfillment.models import ProviderVariantMap

    for i, (bp, pp) in enumerate(pairs):
        product = Product(slug=f"s-{i}", title="T")
        db.add(product)
        await db.flush()
        variant = Variant(product_id=product.id, sku=f"K-{i}", title="v", price_minor=100)
        db.add(variant)
        await db.flush()
        db.add(
            ProviderVariantMap(
                variant_id=variant.id,
                provider="printify",
                provider_variant_id=str(i + 1),
                provider_refs={"product_id": f"p{i}", "blueprint_id": bp, "print_provider_id": pp},
            )
        )
    await db.flush()


async def test_sync_is_bounded_oldest_first_and_survives_a_bad_pair(db):
    await _printify_maps(db, [(1, 1), (2, 2), (3, 3)])
    await _save(db, synced_at=NOW - timedelta(days=2), blueprint=2, provider=2)
    fetcher = _Fetcher()
    fetcher.fail = {(1, 1)}
    report = await shipping.sync_profiles(db, fetcher, NOW, limit=2)
    assert fetcher.calls[0][0] in (1, 3) and (2, 2) not in fetcher.calls  # never-synced first
    assert report == {"synced": 1, "failed": 1, "pending": 1}
    (letter,) = (await db.execute(select(DeadLetter))).scalars().all()
    assert letter.task_name == "shipping.sync"
    # the failed pair kept its old rows (here: none), the good one now has rates
    saved = await repository.last_synced(db, "printify")
    assert (3, 3) in saved and (1, 1) not in saved


async def test_rate_limiting_ends_the_batch_without_an_alert(db):
    await _printify_maps(db, [(1, 1), (2, 2)])
    fetcher = _Fetcher()
    fetcher.limited = {(1, 1), (2, 2)}
    report = await shipping.sync_profiles(db, fetcher, NOW, limit=5)
    assert report["synced"] == 0 and len(fetcher.calls) == 1
    assert (await db.execute(select(DeadLetter))).scalars().all() == []


async def test_a_failed_fetch_leaves_the_old_rates_in_place(db):
    await _printify_maps(db, [(9, 5)])
    await _save(db)
    fetcher = _Fetcher()
    fetcher.fail = {(9, 5)}
    await shipping.sync_profiles(db, fetcher, NOW + timedelta(days=1), limit=5)
    cost = await shipping.quote_from_saved_rates(db, [_line()], "US", NOW)
    assert cost.usd_minor == 1000


async def test_importing_a_product_queues_one_shipping_sync(db):
    from domains.catalog import printify_sync
    from domains.ops.models import TaskOutbox

    raw = json.loads(
        (
            __import__("pathlib").Path(__file__).parent.parent
            / ".printify_raw"
            / "product.69cc23178b0a6595e1041a36.v1.raw.json"
        ).read_text()
    )
    await printify_sync.import_printify_product(db, raw, None)
    norm = printify_sync.normalize_product(raw, None)
    await printify_sync._queue_shipping_sync(db, norm)  # a refresh asks again: still one row
    rows = [
        r
        for r in (await db.execute(select(TaskOutbox))).scalars()
        if r.task_name == "sync.printify_shipping"
    ]
    assert len(rows) == 1 and rows[0].dedupe_key == "shipping:706:99"


# -- what Printify charged versus what we quoted -------------------------------------------


@pytest.mark.parametrize(("charged", "alert"), [(900, True), (800, False), (700, False)])
async def test_underquotes_are_flagged(db, charged, alert):
    from domains.fulfillment import service as fulfillment_service

    order = SimpleNamespace(
        id="00000000-0000-0000-0000-000000000001",
        price_breakdown={"shipping_quote": {"provider_usd_minor": 800, "source": "live"}},
        bulk_meta=None,  # an ordinary order: nothing extra is recorded for it
    )
    fulfillment = SimpleNamespace(raw={})

    async def _noop_save(*_a, **_k):
        return None

    original = repository.save
    repository.save = _noop_save
    try:
        await fulfillment_service._reconcile_shipping(
            db, order, fulfillment, {"total_shipping": charged}
        )
    finally:
        repository.save = original
    assert fulfillment.raw["shipping"] == {
        "quoted_usd_minor": 800,
        "provider_charged_usd_minor": charged,
        "source": "live",
    }
    letters = (await db.execute(select(DeadLetter))).scalars().all()
    assert bool(letters) is alert and (not alert or letters[0].task_name == "shipping.underquoted")


# -- serverless mirrors --------------------------------------------------------------------


@pytest.mark.parametrize(
    "path", ["/internal/sync/release-held-orders", "/internal/sync/printify-shipping"]
)
async def test_pull_routes_need_the_secret(client, monkeypatch, path):
    monkeypatch.delenv("TASK_PULL_SECRET", raising=False)
    assert (await client.post(path)).status_code == 503
    monkeypatch.setenv("TASK_PULL_SECRET", "s3cret")
    assert (await client.post(path, headers={"X-Task-Secret": "wrong"})).status_code == 401
    ok = await client.post(path, headers={"X-Task-Secret": "s3cret"})
    assert ok.status_code == 200
