"""Catalog hardening: access, input contracts, publish gate.

Each test pins a defect found by the catalog router audit so it cannot return:
public reads of unpublished products, an unauthenticated write, 500s on bad
pagination, forgeable sync-owned keys, and products going live that cannot be
fulfilled.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from domains.catalog import repository, service
from domains.catalog.errors import SkuConflictError, SlugConflictError
from domains.catalog.models import Variant
from domains.catalog.schemas import ProductCreate, VariantCreate
from tests.support import map_variant

P = "/api/v1/catalog"


def _body(slug=None, price=2500, variants=None, **extra):
    slug = slug or f"p-{uuid.uuid4().hex[:8]}"
    return {
        "slug": slug,
        "title": "Tee",
        "variants": variants
        if variants is not None
        else [{"sku": f"S-{slug}", "title": "M", "price_minor": price, "position": 0}],
        **extra,
    }


async def _create(client, admin, **kw):
    r = await client.post(f"{P}/products", json=_body(**kw), headers=admin)
    assert r.status_code == 201, r.text[:300]
    return r.json()


async def _publish(client, admin, product):
    await map_variant(client, admin, product["variants"][0]["id"])
    r = await client.post(f"{P}/products/{product['id']}/publish", headers=admin)
    assert r.status_code == 200, r.text[:300]
    return r.json()


# --- access ---------------------------------------------------------------------


async def test_collection_create_requires_admin(client, admin_headers, customer_headers):
    body = {"slug": f"c-{uuid.uuid4().hex[:6]}", "title": "Spring"}
    assert (await client.post(f"{P}/collections", json=body)).status_code == 401
    assert (
        await client.post(f"{P}/collections", json=body, headers=customer_headers)
    ).status_code == 403
    r = await client.post(f"{P}/collections", json=body, headers=admin_headers)
    assert r.status_code == 201


async def test_public_never_sees_unpublished_products(client, admin_headers):
    draft = await _create(client, admin_headers, slug="hidden-draft")
    live = await _create(client, admin_headers, slug="live-tee")
    await _publish(client, admin_headers, live)
    gone = await _create(client, admin_headers, slug="old-tee")
    await _publish(client, admin_headers, gone)
    assert (
        await client.post(f"{P}/products/{gone['id']}/archive", headers=admin_headers)
    ).status_code == 200

    listing = (await client.get(f"{P}/products?page_size=100")).json()
    assert [i["slug"] for i in listing["items"]] == ["live-tee"]
    assert listing["total"] == 1  # the count must not reveal how many drafts exist

    for ref in (f"slug/{draft['slug']}", draft["id"], f"slug/{gone['slug']}", gone["id"]):
        r = await client.get(f"{P}/products/{ref}")
        assert r.status_code == 404, ref
        assert r.json()["error"]["code"] == "product_not_found"

    r = await client.get(f"{P}/products/slug/live-tee")
    assert r.status_code == 200 and "metafields" not in r.json()


async def test_admin_still_sees_every_product(client, admin_headers):
    draft = await _create(client, admin_headers, slug="adm-draft")
    live = await _create(client, admin_headers, slug="adm-live")
    await _publish(client, admin_headers, live)
    listing = (await client.get(f"{P}/products?page_size=100", headers=admin_headers)).json()
    assert listing["total"] == 2
    r = await client.get(f"{P}/products/{draft['id']}", headers=admin_headers)
    assert r.status_code == 200 and r.json()["status"] == "draft" and "metafields" in r.json()


@pytest.mark.parametrize(
    "url",
    [
        f"{P}/products?page=0",
        f"{P}/products?page=-1",
        f"{P}/products?page_size=0",
        f"{P}/products?page_size=1000",
        f"{P}/collections?page=0",
        f"{P}/collections?page_size=1000",
    ],
)
async def test_bad_pagination_is_a_422_envelope(client, url):
    r = await client.get(url)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


# --- input contracts --------------------------------------------------------------


@pytest.mark.parametrize(
    ("price", "ok"),
    [(0, False), (-1, False), (1, True), (2_147_483_647, True), (2_147_483_648, False)],
)
async def test_variant_price_bounds(client, admin_headers, price, ok):
    r = await client.post(f"{P}/products", json=_body(price=price), headers=admin_headers)
    assert (r.status_code == 201) is ok, r.text[:200]
    if not ok:
        assert r.status_code == 422


async def test_compare_at_below_price_and_position_cap_rejected(client, admin_headers):
    low = [{"sku": "A1", "title": "x", "price_minor": 5000, "compare_at_minor": 100}]
    assert (
        await client.post(f"{P}/products", json=_body(variants=low), headers=admin_headers)
    ).status_code == 422
    far = [{"sku": "A2", "title": "x", "price_minor": 100, "position": 10_001}]
    assert (
        await client.post(f"{P}/products", json=_body(variants=far), headers=admin_headers)
    ).status_code == 422
    fine = [{"sku": "A3", "title": "x", "price_minor": 100, "compare_at_minor": 100}]
    assert (
        await client.post(f"{P}/products", json=_body(variants=fine), headers=admin_headers)
    ).status_code == 201


@pytest.mark.parametrize("key", ["provider", "sync", "images_meta", "version"])
async def test_sync_owned_metafield_keys_rejected(client, admin_headers, key):
    r = await client.post(
        f"{P}/products", json=_body(metafields={key: {"x": 1}}), headers=admin_headers
    )
    assert r.status_code == 422
    product = await _create(client, admin_headers)
    r = await client.patch(
        f"{P}/products/{product['id']}", json={"metafields": {key: 1}}, headers=admin_headers
    )
    assert r.status_code == 422


async def test_oversize_metafields_and_attributes_rejected(client, admin_headers):
    big = {"blob": "x" * 20_000}
    assert (
        await client.post(f"{P}/products", json=_body(metafields=big), headers=admin_headers)
    ).status_code == 422
    attrs = [{"sku": "B1", "title": "x", "price_minor": 100, "attributes": {"b": "x" * 5_000}}]
    assert (
        await client.post(f"{P}/products", json=_body(variants=attrs), headers=admin_headers)
    ).status_code == 422


@pytest.mark.parametrize("attr", ["provider_enabled", "cost_minor", "provider_variant_id"])
async def test_sync_owned_variant_attributes_rejected(client, admin_headers, attr):
    v = [{"sku": f"R-{attr}", "title": "x", "price_minor": 100, "attributes": {attr: 1}}]
    r = await client.post(f"{P}/products", json=_body(variants=v), headers=admin_headers)
    assert r.status_code == 422


async def test_patch_merges_metafields_and_can_clear_description(client, admin_headers, db):
    product = await _create(client, admin_headers, description="first")
    row = await repository.get_product(db, uuid.UUID(product["id"]))
    row.metafields = {
        "provider": {"printify_product_id": "abc"},
        "options": [{"name": "Size"}],
        "keep": 1,
    }
    await db.flush()

    r = await client.patch(
        f"{P}/products/{product['id']}",
        json={"metafields": {"keep": None, "note": "hi"}},
        headers=admin_headers,
    )
    meta = r.json()["metafields"]
    assert r.status_code == 200
    # Sync-written keys survive an unrelated edit; null deletes; new keys land.
    assert meta["provider"] == {"printify_product_id": "abc"}
    assert meta["options"] == [{"name": "Size"}]
    assert "keep" not in meta and meta["note"] == "hi"
    assert r.json()["description"] == "first"  # absent key leaves it alone

    r = await client.patch(
        f"{P}/products/{product['id']}", json={"description": None}, headers=admin_headers
    )
    assert r.json()["description"] is None


@pytest.fixture
def image_hosts(monkeypatch):
    monkeypatch.setenv("IMAGE_HOST_ALLOWLIST", "cdn.example.com")
    monkeypatch.delenv("R2_PUBLIC_BASE", raising=False)


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("javascript:alert(1)", False),
        ("http://cdn.example.com/a.png", False),
        ("https://evil.example.org/a.png", False),
        ("https://user:pw@cdn.example.com/a.png", False),
        ("https://cdn.example.com/" + "a" * 2100, False),
        ("https://cdn.example.com/a.png", True),
        ("https://CDN.example.com/b.png", True),
    ],
)
async def test_image_url_rules(client, admin_headers, image_hosts, url, ok):
    product = await _create(client, admin_headers)
    r = await client.post(
        f"{P}/products/{product['id']}/images", json={"url": url}, headers=admin_headers
    )
    assert (r.status_code == 201) is ok, r.text[:200]


async def test_image_url_fails_closed_without_any_allowlist(client, admin_headers, monkeypatch):
    monkeypatch.delenv("IMAGE_HOST_ALLOWLIST", raising=False)
    monkeypatch.delenv("R2_PUBLIC_BASE", raising=False)
    product = await _create(client, admin_headers)
    r = await client.post(
        f"{P}/products/{product['id']}/images",
        json={"url": "https://cdn.example.com/a.png"},
        headers=admin_headers,
    )
    assert r.status_code == 422


async def test_r2_public_base_host_is_allowed(client, admin_headers, monkeypatch):
    monkeypatch.delenv("IMAGE_HOST_ALLOWLIST", raising=False)
    monkeypatch.setenv("R2_PUBLIC_BASE", "https://pub.example-r2.dev/bucket")
    product = await _create(client, admin_headers)
    r = await client.post(
        f"{P}/products/{product['id']}/images",
        json={"url": "https://pub.example-r2.dev/bucket/a.png"},
        headers=admin_headers,
    )
    assert r.status_code == 201


# --- conflicts ----------------------------------------------------------------------


async def test_duplicate_sku_inside_one_request_is_a_variant_conflict(client, admin_headers):
    v = [
        {"sku": "DUP", "title": "A", "price_minor": 100, "position": 0},
        {"sku": "DUP", "title": "B", "price_minor": 100, "position": 1},
    ]
    r = await client.post(f"{P}/products", json=_body(variants=v), headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "variant_conflict"


class _FakeDb:
    def __init__(self):
        self.rolled_back = False

    async def rollback(self):
        self.rolled_back = True


def _race(monkeypatch, *, slug_after, skus_after):
    """Pre-checks say free, the insert then loses a race, the post-rollback
    re-check says what is actually taken."""
    slugs = iter([False, slug_after])
    skus = iter([set(), skus_after])

    async def slug_exists(db, slug):
        return next(slugs)

    async def skus_exist(db, wanted):
        return next(skus)

    async def save(db, *instances):
        raise IntegrityError("insert", {}, Exception("unique violation"))

    monkeypatch.setattr(repository, "slug_exists", slug_exists)
    monkeypatch.setattr(repository, "skus_exist", skus_exist)
    monkeypatch.setattr(repository, "save", save)


def _payload():
    return ProductCreate(
        slug="raced",
        title="T",
        variants=[VariantCreate(sku="RACE-1", title="M", price_minor=100)],
    )


async def test_lost_race_on_sku_is_reported_as_sku_not_slug(monkeypatch):
    _race(monkeypatch, slug_after=False, skus_after={"RACE-1"})
    db = _FakeDb()
    with pytest.raises(SkuConflictError):
        await service.create(db, _payload())
    assert db.rolled_back


async def test_lost_race_on_slug_is_reported_as_slug(monkeypatch):
    _race(monkeypatch, slug_after=True, skus_after=set())
    with pytest.raises(SlugConflictError):
        await service.create(_FakeDb(), _payload())


async def test_unexplained_integrity_error_is_not_blamed_on_the_client(monkeypatch):
    _race(monkeypatch, slug_after=False, skus_after=set())
    with pytest.raises(IntegrityError):
        await service.create(_FakeDb(), _payload())


# --- publish gate ----------------------------------------------------------------------


async def test_publish_refuses_a_product_with_no_variants(client, admin_headers):
    product = await _create(client, admin_headers, variants=[])
    r = await client.post(f"{P}/products/{product['id']}/publish", headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "product_not_sellable"
    assert "no sellable variant" in r.json()["error"]["meta"]["reasons"][0]
    got = await client.get(f"{P}/products/{product['id']}", headers=admin_headers)
    assert got.json()["status"] == "draft"  # a refused publish changes nothing


async def test_publish_refuses_a_variant_with_no_mapping(client, admin_headers):
    product = await _create(client, admin_headers)
    r = await client.post(f"{P}/products/{product['id']}/publish", headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "product_not_sellable"
    assert product["variants"][0]["sku"] in r.json()["error"]["meta"]["reasons"][0]


async def test_publish_needs_print_files_unless_test_provider(client, admin_headers):
    product = await _create(client, admin_headers)
    vid = product["variants"][0]["id"]
    url = f"{P}/products/{product['id']}/publish"

    r = await client.put(
        "/api/v1/fulfillment/variant-map",
        json={"variant_id": vid, "provider": "printify", "provider_variant_id": "1"},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert (await client.post(url, headers=admin_headers)).status_code == 409  # empty files

    r = await client.put(
        "/api/v1/fulfillment/variant-map",
        json={
            "variant_id": vid,
            "provider": "printify",
            "provider_variant_id": "1",
            "print_files": {"urls": ["https://files.example.com/a.png"]},
        },
        headers=admin_headers,
    )
    assert (await client.post(url, headers=admin_headers)).status_code == 200


async def test_publish_refuses_a_zero_priced_or_unavailable_variant(client, admin_headers, db):
    product = await _create(client, admin_headers)
    vid = uuid.UUID(product["variants"][0]["id"])
    await map_variant(client, admin_headers, str(vid))
    variant = await db.get(Variant, vid)

    variant.price_minor = 0
    await db.flush()
    url = f"{P}/products/{product['id']}/publish"
    assert (await client.post(url, headers=admin_headers)).status_code == 409

    variant.price_minor = 2500
    variant.attributes = {"provider_available": False}
    await db.flush()
    assert (await client.post(url, headers=admin_headers)).status_code == 409

    variant.attributes = {}
    await db.flush()
    assert (await client.post(url, headers=admin_headers)).status_code == 200


async def test_archive_is_not_gated(client, admin_headers):
    product = await _create(client, admin_headers, variants=[])
    r = await client.post(f"{P}/products/{product['id']}/archive", headers=admin_headers)
    assert r.status_code == 200 and r.json()["status"] == "archived"


async def test_status_changes_take_the_row_lock(db, monkeypatch):
    """SQLite cannot show the lock itself (see test_catalog_concurrency_pg); this
    pins that every mutating path asks for it."""
    seen: list[bool] = []
    real = repository.get_product

    async def spy(db_, product_id, *, for_update=False):
        seen.append(for_update)
        return await real(db_, product_id, for_update=for_update)

    monkeypatch.setattr(repository, "get_product", spy)
    created = await service.create(db, ProductCreate(slug="lockme", title="T", variants=[]))
    await service.get_by_id(db, created.id)
    await service.update(db, created.id, service.ProductUpdate(title="U"))
    await service.delete_draft(db, created.id)
    assert seen == [False, True, True]
