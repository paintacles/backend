"""One sellable rule across storefront, cart, checkout and fulfillment.

A variant the storefront lists must be judged by the same rule that lets a
customer buy it, and an order must print what was frozen at purchase, not
whatever the variant mapping holds later.
"""

import uuid
from uuid import UUID

import pytest
from sqlalchemy import delete, func, select, update

from domains.catalog import printify_sync, rules
from domains.catalog.artwork_models import OrderArtwork
from domains.catalog.models import Product, ProductStatus, Variant
from domains.fulfillment import service as fulfillment_service
from domains.fulfillment.adapters import registry
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.fulfillment.errors import MissingPrintFilesError, MissingVariantMapError
from domains.fulfillment.models import OrderPrintFile, ProviderVariantMap
from shared.storage import r2
from tests import imagefiles
from tests.support import expected_total, map_variant, pay_body, register

P = "/api/v1/catalog"


def _variant(price=2500, **attrs) -> Variant:
    return Variant(
        id=uuid.uuid4(), sku=f"S-{uuid.uuid4().hex[:6]}", title="M", price_minor=price,
        attributes=attrs, position=0,
    )  # fmt: skip


# --- the predicate ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("attrs", "price", "listed", "sellable"),
    [
        ({}, 2500, True, True),  # manual variants carry no sync flags
        ({"provider_enabled": False}, 2500, False, False),
        ({"listed": False}, 2500, False, False),
        ({"provider_available": False}, 2500, True, False),
        ({}, 0, True, False),
        ({"provider_enabled": True, "listed": True, "provider_available": True}, 1, True, True),
    ],
)
def test_listed_and_sellable(attrs, price, listed, sellable):
    v = _variant(price, **attrs)
    assert rules.is_listed(v) is listed
    assert rules.is_sellable(v) is sellable


# --- cart and checkout -------------------------------------------------------------


async def _live_variant(client, admin, db, price=2500) -> tuple[str, str]:
    slug = f"live-{uuid.uuid4().hex[:8]}"
    r = await client.post(
        f"{P}/products",
        json={
            "slug": slug,
            "title": "T",
            "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": price}],
        },
        headers=admin,
    )
    assert r.status_code == 201, r.text[:200]
    pid, vid = r.json()["id"], r.json()["variants"][0]["id"]
    await map_variant(client, admin, vid)
    assert (await client.post(f"{P}/products/{pid}/publish", headers=admin)).status_code == 200
    return pid, vid


async def _address(client, headers) -> str:
    r = await client.post(
        "/api/v1/customers/me/addresses",
        json={
            "first_name": "A", "last_name": "B", "line1": "1 Rd", "city": "Accra",
            "postal_code": "1", "country": "GH",
        },
        headers=headers,
    )  # fmt: skip
    return r.json()["id"]


async def _cart(client, headers) -> str:
    return (await client.post("/api/v1/orders/carts", headers=headers)).json()["id"]


async def _add(client, headers, cart, vid, qty=1):
    return await client.post(
        f"/api/v1/orders/carts/{cart}/items",
        json={"variant_id": vid, "quantity": qty},
        headers=headers,
    )


async def _checkout(client, headers, cart, address, key):
    body = {"cart_id": cart, "address_id": address}
    body["expected_total_minor"] = await expected_total(client, headers, body)
    return await client.post(
        "/api/v1/orders/checkout", json=body, headers={**headers, "Idempotency-Key": key}
    )


UNSELLABLE = [
    {"provider_enabled": False},
    {"listed": False},
    {"provider_available": False},
]


@pytest.mark.parametrize("attrs", UNSELLABLE)
async def test_unsellable_variant_cannot_enter_a_cart(
    client, admin_headers, customer_headers, db, attrs
):
    _, vid = await _live_variant(client, admin_headers, db)
    variant = await db.get(Variant, UUID(vid))
    variant.attributes = attrs
    await db.flush()
    cart = await _cart(client, customer_headers)
    r = await _add(client, customer_headers, cart, vid)
    assert r.status_code == 409 and r.json()["error"]["code"] == "variant_unavailable"


@pytest.mark.parametrize("attrs", UNSELLABLE)
async def test_checkout_refuses_a_variant_that_went_unsellable_after_carting(
    client, admin_headers, customer_headers, db, attrs
):
    _, vid = await _live_variant(client, admin_headers, db)
    cart = await _cart(client, customer_headers)
    address = await _address(client, customer_headers)
    assert (await _add(client, customer_headers, cart, vid)).status_code == 200

    variant = await db.get(Variant, UUID(vid))
    variant.attributes = attrs
    await db.flush()
    r = await _checkout(client, customer_headers, cart, address, "k-" + uuid.uuid4().hex[:8])
    assert r.status_code == 409 and r.json()["error"]["code"] == "variant_unavailable"


async def test_checkout_refuses_a_zero_priced_variant(client, admin_headers, customer_headers, db):
    _, vid = await _live_variant(client, admin_headers, db)
    cart = await _cart(client, customer_headers)
    address = await _address(client, customer_headers)
    assert (await _add(client, customer_headers, cart, vid)).status_code == 200
    variant = await db.get(Variant, UUID(vid))
    variant.price_minor = 0
    await db.flush()
    r = await _checkout(client, customer_headers, cart, address, "k-" + uuid.uuid4().hex[:8])
    assert r.status_code == 409 and r.json()["error"]["code"] == "variant_unavailable"


async def test_unknown_and_unpublished_variants_cannot_be_carted(
    client, admin_headers, customer_headers
):
    cart = await _cart(client, customer_headers)
    unknown = await _add(client, customer_headers, cart, str(uuid.uuid4()))
    assert unknown.status_code == 409 and unknown.json()["error"]["code"] == "variant_unavailable"

    draft = await client.post(
        f"{P}/products",
        json={
            "slug": "draft-only",
            "title": "T",
            "variants": [{"sku": "DRAFT-1", "title": "M", "price_minor": 100}],
        },
        headers=admin_headers,
    )
    r = await _add(client, customer_headers, cart, draft.json()["variants"][0]["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "variant_unavailable"


async def test_checkout_replay_returns_the_same_order_even_if_stock_changed(
    client, admin_headers, customer_headers, db
):
    _, vid = await _live_variant(client, admin_headers, db)
    cart = await _cart(client, customer_headers)
    address = await _address(client, customer_headers)
    await _add(client, customer_headers, cart, vid)
    key = "replay-" + uuid.uuid4().hex[:8]
    first = await _checkout(client, customer_headers, cart, address, key)
    assert first.status_code == 201

    variant = await db.get(Variant, UUID(vid))
    variant.attributes = {"provider_available": False}
    await db.flush()
    replay = await _checkout(client, customer_headers, cart, address, key)
    assert replay.status_code == 201 and replay.json()["id"] == first.json()["id"]


# --- storefront payload ------------------------------------------------------------------


async def test_storefront_shows_availability_and_only_options_still_in_use(
    client, admin_headers, db
):
    slug = "options-tee"
    sizes = ["S", "M", "L"]
    r = await client.post(
        f"{P}/products",
        json={
            "slug": slug,
            "title": "T",
            "metafields": {
                "options": [
                    {
                        "name": "Size",
                        "type": "size",
                        "values": [{"id": i, "title": t, "hex": None} for i, t in enumerate(sizes)],
                    }
                ]
            },
            "variants": [
                {
                    "sku": f"OPT-{t}", "title": t, "price_minor": 100, "position": i,
                    "attributes": {"options": {"Size": t}},
                }
                for i, t in enumerate(sizes)
            ],
        },
        headers=admin_headers,
    )  # fmt: skip
    assert r.status_code == 201, r.text[:300]
    handle = r.json()["handle"]
    for v in r.json()["variants"]:
        await map_variant(client, admin_headers, v["id"])
    assert (
        await client.post(f"{P}/products/{r.json()['id']}/publish", headers=admin_headers)
    ).status_code == 200

    by_size = {v["title"]: await db.get(Variant, UUID(v["id"])) for v in r.json()["variants"]}
    by_size["S"].attributes = {**by_size["S"].attributes, "provider_available": False}
    by_size["M"].attributes = {**by_size["M"].attributes, "provider_enabled": False}
    await db.flush()

    body = (await client.get(f"{P}/products/handle/{handle}/storefront")).json()
    shown = {v["title"]: v["available"] for v in body["variants"]}
    assert shown == {"S": False, "L": True}  # M is retired: not shown at all
    assert [val["title"] for val in body["options"][0]["values"]] == ["S", "L"]

    # The same view is what an anonymous product read returns.
    again = (await client.get(f"{P}/products/handle/{handle}")).json()
    assert {v["title"] for v in again["variants"]} == {"S", "L"}


def test_options_are_left_alone_when_no_variant_carries_option_data():
    product = Product(
        id=uuid.uuid4(), slug="manual", title="T", status=ProductStatus.ACTIVE,
        metafields={"options": [{"name": "Size", "values": [{"title": "S"}, {"title": "M"}]}]},
        variants=[_variant()], images=[],
    )  # fmt: skip
    view = printify_sync.present_public(product)
    assert [v["title"] for v in view["options"][0]["values"]] == ["S", "M"]


# --- fulfillment prints what was frozen ------------------------------------------------------


@pytest.fixture
def storage(monkeypatch):
    stored: dict[str, bytes] = {}

    async def fake_put(key, data, content_type):
        stored[key] = data

    monkeypatch.setattr(r2, "aput_bytes", fake_put)
    monkeypatch.setattr(
        r2,
        "presigned_download_url",
        lambda key, expires_in=3600: f"https://signed.example/{key}?ttl={expires_in}",
    )
    return stored


class _Capture:
    """Provider stand-in that records the order it is asked to print."""

    name = "capture"
    orders: list = []  # noqa: RUF012

    async def create_order(self, payload):
        _Capture.orders.append(payload)
        return await TestAdapter().create_order(payload)

    async def get_order(self, *, provider_order_id):
        return await TestAdapter().get_order(provider_order_id=provider_order_id)

    def map_status(self, status_raw, *, has_tracking):
        return TestAdapter().map_status(status_raw, has_tracking=has_tracking)


async def _map_all(client, admin, vid, urls, refs=None, pv="pv-1"):
    for provider in ("printify", "printful", "test"):
        body = {
            "variant_id": vid, "provider": provider, "provider_variant_id": pv,
            "print_files": {"urls": urls},
        }  # fmt: skip
        if refs is not None:
            body["provider_refs"] = refs
        r = await client.put("/api/v1/fulfillment/variant-map", json=body, headers=admin)
        assert r.status_code == 200, r.text[:200]


async def _paid_order(client, admin, db, *, artwork: bytes | None, map_urls, refs=None, pv="pv-1"):
    slug = f"frz-{uuid.uuid4().hex[:8]}"
    created = await client.post(
        f"{P}/products",
        json={
            "slug": slug,
            "title": "T",
            "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": 2500}],
        },
        headers=admin,
    )
    pid, vid = created.json()["id"], created.json()["variants"][0]["id"]
    await _map_all(client, admin, vid, map_urls, refs, pv)
    assert (await client.post(f"{P}/products/{pid}/publish", headers=admin)).status_code == 200
    if artwork is not None:
        up = await client.post(
            f"{P}/products/{pid}/artwork?placement=front",
            files={"file": ("a.png", artwork, "image/png")},
            headers=admin,
        )
        assert up.status_code == 201, up.text[:200]
    h = await register(client)
    cart, address = await _cart(client, h), await _address(client, h)
    await _add(client, h, cart, vid)
    order = (await _checkout(client, h, cart, address, "k-" + uuid.uuid4().hex[:8])).json()
    paid = await client.post(
        f"/api/v1/payments/orders/{order['id']}/pay", json=pay_body(), headers=h
    )
    assert paid.status_code == 201, paid.text[:300]
    return order, vid, slug


async def test_artwork_is_product_information_and_never_reaches_checkout_or_fulfillment(
    client, admin_headers, db, storage, monkeypatch
):
    """A product's print file sits beside the sale, not in it: checkout freezes nothing from it
    and the provider is sent the variant mapping's files, whatever artwork exists."""
    art = imagefiles.png(tag=b"artwork" * 4)
    order, vid, slug = await _paid_order(
        client, admin_headers, db, artwork=art, map_urls=["https://files.example/a.png"]
    )
    assert len(storage) == 1  # the print file was stored...
    assert await db.scalar(select(func.count()).select_from(OrderArtwork)) == 0  # ...not frozen

    # After the sale a different file is uploaded and the mapping is repointed.
    await _map_all(client, admin_headers, vid, ["https://new.example/mutable.png"])

    _Capture.orders = []
    monkeypatch.setattr(registry, "get", lambda name: _Capture())
    fulfillment = await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")

    assert _Capture.orders[0].lines[0].files == ["https://files.example/a.png"]
    assert fulfillment.raw["files_source"] == {f"S-{slug}": "map_snapshot"}


async def test_there_is_no_per_variant_artwork_and_no_order_artwork_endpoint(
    client, admin_headers, customer_headers
):
    variant = "00000000-0000-0000-0000-000000000001"
    files = {"file": ("a.png", imagefiles.png(), "image/png")}
    up = await client.post(f"{P}/variants/{variant}/artwork", files=files, headers=admin_headers)
    assert up.status_code in (404, 405)
    order = await client.get(f"{P}/orders/{variant}/artwork", headers=customer_headers)
    assert order.status_code == 404
    grant = await client.post(
        f"{P}/media/upload-grant",
        json={"variant_id": variant, "content_type": "image/png", "filename": "a.png"},
        headers=admin_headers,
    )
    assert grant.status_code == 422  # a grant names a product and a position


async def test_line_without_artwork_prints_the_mapping_as_it_was_at_checkout(
    client, admin_headers, db, storage, monkeypatch
):
    order, vid, slug = await _paid_order(
        client, admin_headers, db, artwork=None, map_urls=["https://files.example/a.png"]
    )
    # After the sale the mapping is repointed AND the provider variant is changed.
    for provider in ("printify", "printful", "test"):
        r = await client.put(
            "/api/v1/fulfillment/variant-map",
            json={
                "variant_id": vid, "provider": provider, "provider_variant_id": "pv-CHANGED",
                "print_files": {"urls": ["https://files.example/EDITED.png"]},
            },
            headers=admin_headers,
        )  # fmt: skip
        assert r.status_code == 200
    _Capture.orders = []
    monkeypatch.setattr(registry, "get", lambda name: _Capture())
    fulfillment = await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")
    line = _Capture.orders[0].lines[0]
    assert line.files == ["https://files.example/a.png"]
    assert line.provider_variant_id == "pv-1"  # not "pv-CHANGED"
    assert fulfillment.raw["files_source"] == {f"S-{slug}": "map_snapshot"}


async def test_every_new_order_line_gets_a_frozen_mapping_row(client, admin_headers, db, storage):
    _order, _, _ = await _paid_order(
        client, admin_headers, db, artwork=None, map_urls=["https://files.example/a.png"]
    )
    rows = (await db.execute(select(OrderPrintFile))).scalars().all()
    assert len(rows) == 1
    assert rows[0].provider == "printify"
    assert rows[0].provider_variant_id == "pv-1"
    assert rows[0].urls == ["https://files.example/a.png"]


async def test_files_added_after_purchase_complete_a_line_that_had_none(
    client, admin_headers, db, storage, monkeypatch
):
    order, vid, slug = await _paid_order(client, admin_headers, db, artwork=None, map_urls=[])
    _Capture.orders = []
    monkeypatch.setattr(registry, "get", lambda name: _Capture())
    with pytest.raises(MissingPrintFilesError):  # nothing to print yet: refused, nothing sent
        await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")
    assert _Capture.orders == []

    # The operator repairs the paid order by supplying the missing files.
    await _map_all(client, admin_headers, vid, ["https://files.example/added-later.png"])
    fulfillment = await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")
    assert _Capture.orders[0].lines[0].files == ["https://files.example/added-later.png"]
    assert fulfillment.raw["files_source"] == {f"S-{slug}": "map_completed"}


async def test_completion_never_overrides_what_existed_at_purchase(
    client, admin_headers, db, storage, monkeypatch
):
    # Variant id existed at purchase, files did not. Later the operator adds files AND
    # changes the provider variant: only the missing part (files) may come from the edit.
    order, vid, _ = await _paid_order(client, admin_headers, db, artwork=None, map_urls=[])
    for provider in ("printify", "printful", "test"):
        r = await client.put(
            "/api/v1/fulfillment/variant-map",
            json={
                "variant_id": vid, "provider": provider, "provider_variant_id": "pv-CHANGED",
                "print_files": {"urls": ["https://files.example/added-later.png"]},
            },
            headers=admin_headers,
        )  # fmt: skip
        assert r.status_code == 200
    _Capture.orders = []
    monkeypatch.setattr(registry, "get", lambda name: _Capture())
    await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")
    line = _Capture.orders[0].lines[0]
    assert line.provider_variant_id == "pv-1"  # the frozen id wins
    assert line.files == ["https://files.example/added-later.png"]  # the missing part is filled


async def test_order_placed_before_snapshots_existed_routes_from_the_live_mapping(
    client, admin_headers, db, storage, monkeypatch
):
    order, _, slug = await _paid_order(
        client, admin_headers, db, artwork=None, map_urls=["https://files.example/a.png"]
    )
    await db.execute(delete(OrderPrintFile))  # simulate a pre-migration order
    await db.flush()
    _Capture.orders = []
    monkeypatch.setattr(registry, "get", lambda name: _Capture())
    fulfillment = await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")
    assert _Capture.orders[0].lines[0].files == ["https://files.example/a.png"]
    assert fulfillment.raw["files_source"] == {f"S-{slug}": "map_live"}


async def test_mapping_missing_at_purchase_can_be_supplied_afterwards(
    client, admin_headers, db, storage, monkeypatch
):
    order, _, slug = await _paid_order(
        client, admin_headers, db, artwork=None, map_urls=["https://files.example/a.png"]
    )
    # As if no mapping existed for this order's provider when it was placed.
    await db.execute(update(OrderPrintFile).values(provider_variant_id=None, urls=[]))
    await db.flush()
    _Capture.orders = []
    monkeypatch.setattr(registry, "get", lambda name: _Capture())
    fulfillment = await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")
    line = _Capture.orders[0].lines[0]
    assert (line.provider_variant_id, line.files) == ("pv-1", ["https://files.example/a.png"])
    assert fulfillment.raw["files_source"] == {f"S-{slug}": "map_completed"}


async def test_mapping_missing_at_purchase_and_still_missing_is_refused(
    client, admin_headers, db, storage, monkeypatch
):
    order, _, _ = await _paid_order(
        client, admin_headers, db, artwork=None, map_urls=["https://files.example/a.png"]
    )
    await db.execute(update(OrderPrintFile).values(provider_variant_id=None, urls=[]))
    await db.execute(delete(ProviderVariantMap))  # and nobody has mapped it since
    await db.flush()
    _Capture.orders = []
    monkeypatch.setattr(registry, "get", lambda name: _Capture())
    with pytest.raises(MissingVariantMapError):
        await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")
    assert _Capture.orders == []


_REFS = {
    "product_id": "5bfd0b66a342bcc9b5563216",
    "blueprint_id": 9,
    "print_provider_id": 5,
    "print_positions": ["front"],
}


async def test_provider_refs_are_frozen_with_the_order_and_sent_to_the_adapter(
    client, admin_headers, db, storage, monkeypatch
):
    order, vid, _ = await _paid_order(
        client,
        admin_headers,
        db,
        artwork=None,
        map_urls=["https://files.example/a.png"],
        refs=_REFS,
    )
    # After the sale the mapping's refs are repointed: the sold order keeps the old ones.
    await _map_all(
        client, admin_headers, vid, ["https://files.example/a.png"], {"product_id": "NEW"}
    )
    _Capture.orders = []
    monkeypatch.setattr(registry, "get", lambda name: _Capture())
    await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")
    assert _Capture.orders[0].lines[0].provider_refs == _REFS


async def test_admin_edit_of_print_files_keeps_the_synced_refs(client, admin_headers, db, storage):
    _, vid, _ = await _paid_order(
        client,
        admin_headers,
        db,
        artwork=None,
        map_urls=["https://files.example/a.png"],
        refs=_REFS,
    )
    r = await client.put(
        "/api/v1/fulfillment/variant-map",
        json={
            "variant_id": vid, "provider": "printify", "provider_variant_id": "pv-1",
            "print_files": {"urls": ["https://files.example/b.png"]},
        },
        headers=admin_headers,
    )  # fmt: skip
    assert r.status_code == 200
    assert r.json()["provider_refs"] == _REFS


async def test_printify_line_without_refs_stays_paid_and_unrouted(
    client, admin_headers, db, storage, monkeypatch
):
    from domains.fulfillment.adapters.printify import PrintifyAdapter
    from domains.fulfillment.errors import MissingProviderRefsError
    from domains.fulfillment.models import Fulfillment

    class _PrintifyShape(_Capture):
        async def create_order(self, payload):
            PrintifyAdapter.build_line_items(payload.lines)  # the real line builder
            return await super().create_order(payload)

    order, _, _ = await _paid_order(
        client,
        admin_headers,
        db,
        artwork=None,
        map_urls=["https://files.example/a.png"],
        pv="17887",
    )
    _Capture.orders = []
    monkeypatch.setattr(registry, "get", lambda name: _PrintifyShape())
    with pytest.raises(MissingProviderRefsError) as caught:
        await fulfillment_service.route(db, UUID(order["id"]), "admin:pytest")
    assert "missing print_provider_id or blueprint_id" in str(caught.value)
    assert _Capture.orders == []
    assert (await db.execute(select(Fulfillment))).scalars().all() == []
