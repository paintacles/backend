"""Every product sold here must be able to carry a gift message, so a synced product can only
be published when its print provider is one cleared for it."""

import json
from pathlib import Path

import pytest

from domains.catalog import gifting, printify_sync, repository, service
from domains.catalog.errors import ProductNotSellableError

RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)
P = "/api/v1/catalog"


@pytest.fixture(scope="module")
def raw():
    return json.loads(RAW.read_text())


def _meta(provider_id=None):
    return {} if provider_id is None else {"provider": {"print_provider_id": provider_id}}


def _refused_for(exc: ProductNotSellableError) -> list[str]:
    return [r for r in exc.reasons if "gift messages" in r]


def test_a_cleared_provider_passes_and_another_is_named():
    (cleared,) = list(gifting.GIFT_PROVIDER_IDS)[:1]
    assert gifting.unsupported_reason(_meta(cleared)) is None
    reason = gifting.unsupported_reason(_meta(cleared + 1000))
    assert reason is not None and str(cleared + 1000) in reason


def test_a_product_made_by_hand_has_no_provider_to_check():
    assert gifting.unsupported_reason({}) is None
    assert gifting.unsupported_reason(None) is None
    assert gifting.unsupported_reason({"provider": {"print_provider_id": True}}) is None


async def _gate(db, raw, provider_id):
    product, _ = await printify_sync.import_printify_product(
        db, {**raw, "print_provider_id": provider_id}, None
    )
    await db.flush()
    loaded = await repository.get_product(db, product.id)
    try:
        await service._assert_sellable(db, loaded)
    except ProductNotSellableError as exc:
        return exc
    return None


async def test_publishing_a_product_from_an_uncleared_provider_is_refused(db, raw):
    other = max(gifting.GIFT_PROVIDER_IDS) + 1
    refused = await _gate(db, raw, other)
    assert refused is not None
    assert len(_refused_for(refused)) == 1 and str(other) in _refused_for(refused)[0]


async def test_a_cleared_provider_adds_no_gift_reason(db, raw):
    refused = await _gate(db, raw, next(iter(gifting.GIFT_PROVIDER_IDS)))
    # Print files are not mapped in this fixture, so the publish is refused for that instead.
    assert refused is not None and _refused_for(refused) == []


async def test_the_admin_view_shows_the_provider_id(client, admin_headers, db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    await db.flush()
    r = await client.get(f"{P}/products/{product.id}", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["print_provider_id"] == raw["print_provider_id"]


async def test_the_publish_route_reports_the_provider_reason(client, admin_headers, db, raw):
    other = max(gifting.GIFT_PROVIDER_IDS) + 1
    product, _ = await printify_sync.import_printify_product(
        db, {**raw, "print_provider_id": other}, None
    )
    await db.flush()
    r = await client.post(f"{P}/products/{product.id}/publish", headers=admin_headers)
    assert r.status_code == 409
    assert any(str(other) in reason for reason in r.json()["error"]["meta"]["reasons"])
