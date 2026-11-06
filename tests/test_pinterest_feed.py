"""Tests for Pinterest Shopping Catalog XML feed and channel management."""

import uuid
import xml.etree.ElementTree as ET

import pytest

from domains.catalog.models import (
    Category,
    Collection,
    CollectionMember,
    Product,
    ProductImage,
    ProductStatus,
    Variant,
)
from domains.catalog.schemas import check_metafields
from domains.integrations.pinterest.service import (
    PINTEREST_NS,
    generate_feed,
    resolve_product_taxonomy,
)
from tests.support import map_variant


def test_check_metafields_channels_validation():
    # Valid channel metafield
    valid = {"channels": {"pinterest": True, "google": False}}
    assert check_metafields(valid) == valid

    # Non-dict channels must raise TypeError
    with pytest.raises(TypeError, match="metafields.channels must be an object"):
        check_metafields({"channels": "invalid"})

    # Non-bool channel value must raise TypeError
    with pytest.raises(TypeError, match="must be a boolean"):
        check_metafields({"channels": {"pinterest": "yes"}})

    # Reserved keys still raise ValueError
    with pytest.raises(ValueError, match="reserved metafield keys"):
        check_metafields({"provider": {}})


def test_resolve_product_taxonomy():
    cat = Category(
        id=uuid.uuid4(),
        slug="mugs",
        uid="c1234567",
        name="Ceramic Mugs",
    )
    coll = Collection(
        id=uuid.uuid4(),
        slug="autumn-specials",
        uid="k1234567",
        title="Autumn Specials 2026",
    )
    prod = Product(
        id=uuid.uuid4(),
        slug="pumpkin-mug",
        uid="p1234567",
        title="Pumpkin Mug",
        category=cat,
        metafields={"tags": ["seasonal", "handmade"]},
    )

    taxonomy = resolve_product_taxonomy(prod, [coll])
    assert taxonomy["google_product_category"] == "Ceramic Mugs"
    assert taxonomy["product_type"] == "Ceramic Mugs > Autumn Specials 2026"
    assert taxonomy["custom_label_0"] == "autumn-specials"
    assert taxonomy["custom_label_1"] == "mugs"
    assert taxonomy["custom_label_2"] == "seasonal"


async def test_robots_txt_allows_pinterestbot(client):
    r = await client.get("/robots.txt")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "User-agent: Pinterestbot" in r.text
    assert "Allow: /api/v1/integrations/pinterest/feed.xml" in r.text
    assert "User-agent: *" in r.text
    assert "Disallow: /" in r.text


async def _create_live_product(
    client, admin_headers, slug: str, title: str, price_minor: int = 2500
):
    r = await client.post(
        "/api/v1/catalog/products",
        json={
            "slug": slug,
            "title": title,
            "variants": [
                {
                    "sku": f"SKU-{slug}",
                    "title": "Default",
                    "price_minor": price_minor,
                    "position": 0,
                }
            ],
        },
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    created = r.json()
    variant_id = created["variants"][0]["id"]
    await map_variant(client, admin_headers, variant_id)

    pub = await client.post(
        f"/api/v1/catalog/products/{created['id']}/publish", headers=admin_headers
    )
    assert pub.status_code == 200, pub.text
    return created


async def test_generate_pinterest_feed_xml(db):
    # Seed category, manual collection, and active product directly in DB session
    cat = Category(
        id=uuid.uuid4(),
        slug="drinkware",
        uid="c9876543",
        name="Artisan Drinkware",
    )
    coll = Collection(
        id=uuid.uuid4(),
        slug="autumn-collection",
        uid="k9876543",
        title="Autumn 2026",
        rule=None,
    )
    prod = Product(
        id=uuid.uuid4(),
        slug="forest-mug",
        uid="u9876543",
        title="Forest Green Mug & Saucer",
        description="A beautiful ceramic mug with <special> & 'quote' characters.",
        status=ProductStatus.ACTIVE,
        category_id=cat.id,
        metafields={"tags": ["forest", "tableware"]},
    )
    member = CollectionMember(
        id=uuid.uuid4(),
        collection_id=coll.id,
        product_id=prod.id,
        position=0,
    )
    variant1 = Variant(
        id=uuid.uuid4(),
        product_id=prod.id,
        sku="SKU-FOREST-001",
        title="Standard",
        price_minor=2800,
        compare_at_minor=3200,
        attributes={"provider_enabled": True, "listed": True, "provider_available": True},
        position=0,
    )
    variant2 = Variant(
        id=uuid.uuid4(),
        product_id=prod.id,
        sku="SKU-FOREST-002",
        title="Large (Out of Stock)",
        price_minor=3500,
        compare_at_minor=None,
        attributes={"provider_enabled": True, "listed": True, "provider_available": False},
        position=1,
    )
    img = ProductImage(
        id=uuid.uuid4(),
        product_id=prod.id,
        url="https://images.example.com/mug.jpg",
        position=0,
    )
    db.add_all([cat, coll, prod])
    await db.flush()
    db.add_all([member, variant1, variant2, img])
    await db.flush()

    xml_bytes = await generate_feed(db, base_storefront_url="https://paintacles.com")
    root = ET.fromstring(xml_bytes)
    assert root.tag == "rss"

    channel = root.find("channel")
    assert channel is not None
    assert channel.find("title").text == "Paintacles Catalog"

    items = channel.findall("item")
    assert len(items) >= 2

    # In-stock variant
    item1 = next(it for it in items if it.find(f"{{{PINTEREST_NS}}}id").text == "SKU-FOREST-001")
    assert item1.find(f"{{{PINTEREST_NS}}}title").text == "Forest Green Mug & Saucer"
    assert "special" in item1.find(f"{{{PINTEREST_NS}}}description").text
    assert item1.find(f"{{{PINTEREST_NS}}}price").text == "32.00 USD"
    assert item1.find(f"{{{PINTEREST_NS}}}sale_price").text == "28.00 USD"
    assert item1.find(f"{{{PINTEREST_NS}}}availability").text == "in stock"
    assert item1.find(f"{{{PINTEREST_NS}}}image_link").text == "https://images.example.com/mug.jpg"
    assert (
        item1.find(f"{{{PINTEREST_NS}}}link").text
        == "https://paintacles.com/products/forest-mug-u9876543?variant=SKU-FOREST-001"
    )
    # Taxonomy tags resolved from category and manual collection
    assert item1.find(f"{{{PINTEREST_NS}}}google_product_category").text == "Artisan Drinkware"
    assert item1.find(f"{{{PINTEREST_NS}}}product_type").text == "Artisan Drinkware > Autumn 2026"
    assert item1.find(f"{{{PINTEREST_NS}}}custom_label_0").text == "autumn-collection"
    assert item1.find(f"{{{PINTEREST_NS}}}custom_label_1").text == "drinkware"
    assert item1.find(f"{{{PINTEREST_NS}}}custom_label_2").text == "forest"

    # Out-of-stock listed variant
    item2 = next(it for it in items if it.find(f"{{{PINTEREST_NS}}}id").text == "SKU-FOREST-002")
    assert item2.find(f"{{{PINTEREST_NS}}}price").text == "35.00 USD"
    assert item2.find(f"{{{PINTEREST_NS}}}sale_price") is None
    assert item2.find(f"{{{PINTEREST_NS}}}availability").text == "out of stock"


async def test_bulk_channel_update_and_feed_endpoint(client, admin_headers):
    # 1. Create two live products
    slug1 = f"p1-{uuid.uuid4().hex[:6]}"
    slug2 = f"p2-{uuid.uuid4().hex[:6]}"
    p1 = await _create_live_product(client, admin_headers, slug1, "Product One")
    _p2 = await _create_live_product(client, admin_headers, slug2, "Product Two")

    # 2. Both appear in feed initially
    r_feed = await client.get("/api/v1/integrations/pinterest/feed.xml")
    assert r_feed.status_code == 200
    assert r_feed.headers["content-type"].startswith("application/xml")
    assert "public, max-age=" in r_feed.headers["cache-control"]
    assert f"SKU-{slug1}" in r_feed.text
    assert f"SKU-{slug2}" in r_feed.text

    # 3. Unauthenticated bulk toggle fails with 401
    unauth = await client.post(
        "/api/v1/catalog/products/bulk/channels",
        json={"product_ids": [p1["id"]], "channel": "pinterest", "enabled": False},
    )
    assert unauth.status_code == 401

    # 4. Authenticated admin disables Pinterest for p1
    bulk_res = await client.post(
        "/api/v1/catalog/products/bulk/channels",
        json={"product_ids": [p1["id"]], "channel": "pinterest", "enabled": False},
        headers=admin_headers,
    )
    assert bulk_res.status_code == 200
    assert bulk_res.json() == {
        "channel": "pinterest",
        "enabled": False,
        "updated": 1,
        "skipped": [],
    }

    # 5. Feed now includes p2 but excludes p1
    r_feed_after = await client.get("/api/v1/integrations/pinterest/feed.xml")
    assert r_feed_after.status_code == 200
    assert f"SKU-{slug1}" not in r_feed_after.text
    assert f"SKU-{slug2}" in r_feed_after.text

    # 6. Re-enable p1
    re_enable = await client.post(
        "/api/v1/catalog/products/bulk/channels",
        json={"product_ids": [p1["id"]], "channel": "pinterest", "enabled": True},
        headers=admin_headers,
    )
    assert re_enable.status_code == 200
    assert re_enable.json()["updated"] == 1

    r_feed_restored = await client.get("/api/v1/integrations/pinterest/feed.xml")
    assert f"SKU-{slug1}" in r_feed_restored.text


async def test_pinterest_feed_prefers_r2_rendition_over_fallback_url(db):
    prod = Product(
        id=uuid.uuid4(),
        slug="festive-shirt",
        uid="u1122334",
        title="Festive Holiday Shirt",
        description="A cozy winter shirt.",
        status=ProductStatus.ACTIVE,
    )
    variant = Variant(
        id=uuid.uuid4(),
        product_id=prod.id,
        sku="SKU-FESTIVE-001",
        title="Medium",
        price_minor=2500,
        attributes={"provider_enabled": True, "listed": True, "provider_available": True},
        position=0,
    )
    fallback_url = "https://images-api.printify.com/mockup/123/shirt.jpg"
    r2_large_url = "https://pub.r2.dev/renditions/abc/1200.webp"
    img = ProductImage(
        id=uuid.uuid4(),
        product_id=prod.id,
        url=fallback_url,
        position=0,
        renditions=[
            {"width": 320, "height": 320, "url": "https://pub.r2.dev/renditions/abc/320.webp"},
            {"width": 1200, "height": 1200, "url": r2_large_url},
        ],
    )
    db.add_all([prod, variant, img])
    await db.flush()

    xml_bytes = await generate_feed(db, base_storefront_url="https://paintacles.com")
    root = ET.fromstring(xml_bytes)
    item = root.find("channel").find("item")
    image_link = item.find(f"{{{PINTEREST_NS}}}image_link").text

    assert image_link == r2_large_url
    assert "printify.com" not in image_link


async def test_pinterest_feed_additional_images_deduplication_and_fallback(db):
    prod = Product(
        id=uuid.uuid4(),
        slug="sweater",
        uid="u9988776",
        title="Cozy Wool Sweater",
        description="Warm winter wool sweater.",
        status=ProductStatus.ACTIVE,
    )
    v1 = Variant(
        id=uuid.uuid4(),
        product_id=prod.id,
        sku="SKU-SWEATER-001",
        title="Small",
        price_minor=4500,
        attributes={"provider_enabled": True, "listed": True, "provider_available": True},
        position=0,
    )
    v2 = Variant(
        id=uuid.uuid4(),
        product_id=prod.id,
        sku="SKU-SWEATER-002",
        title="Large",
        price_minor=4500,
        attributes={"provider_enabled": True, "listed": True, "provider_available": True},
        position=1,
    )
    # Default image with R2 rendition
    img1 = ProductImage(
        id=uuid.uuid4(),
        product_id=prod.id,
        url="https://images-api.printify.com/mockup/1.jpg",
        position=0,
        renditions=[
            {"width": 1200, "height": 1200, "url": "https://pub.r2.dev/renditions/1/1200.webp"}
        ],
    )
    # Additional image 2 with R2 rendition
    img2 = ProductImage(
        id=uuid.uuid4(),
        product_id=prod.id,
        url="https://images-api.printify.com/mockup/2.jpg",
        position=1,
        renditions=[
            {"width": 1200, "height": 1200, "url": "https://pub.r2.dev/renditions/2/1200.webp"}
        ],
    )
    # Duplicate image with exact same rendition as img2 (should be deduplicated)
    img3 = ProductImage(
        id=uuid.uuid4(),
        product_id=prod.id,
        url="https://images-api.printify.com/mockup/3.jpg",
        position=2,
        renditions=[
            {"width": 1200, "height": 1200, "url": "https://pub.r2.dev/renditions/2/1200.webp"}
        ],
    )
    # Variant 2 matched image with no renditions and empty url (should fall back to default)
    img_v2_empty = ProductImage(
        id=uuid.uuid4(),
        product_id=prod.id,
        variant_id=v2.id,
        url="",
        position=3,
        renditions=[],
    )
    db.add_all([prod, v1, v2])
    await db.flush()
    db.add_all([img1, img2, img3, img_v2_empty])
    await db.flush()

    xml_bytes = await generate_feed(db, base_storefront_url="https://paintacles.com")
    root = ET.fromstring(xml_bytes)
    items = root.find("channel").findall("item")
    assert len(items) == 2

    # Variant 1: uses img1 as main image, img2 as additional image (img3 duplicate omitted)
    item_v1 = next(it for it in items if it.find(f"{{{PINTEREST_NS}}}id").text == "SKU-SWEATER-001")
    assert (
        item_v1.find(f"{{{PINTEREST_NS}}}image_link").text
        == "https://pub.r2.dev/renditions/1/1200.webp"
    )
    add_links_v1 = [el.text for el in item_v1.findall(f"{{{PINTEREST_NS}}}additional_image_link")]
    assert add_links_v1 == ["https://pub.r2.dev/renditions/2/1200.webp"]
    assert "https://pub.r2.dev/renditions/1/1200.webp" not in add_links_v1

    # Variant 2: matched image was empty, so it safely fell back to img1 default URL
    item_v2 = next(it for it in items if it.find(f"{{{PINTEREST_NS}}}id").text == "SKU-SWEATER-002")
    assert (
        item_v2.find(f"{{{PINTEREST_NS}}}image_link").text
        == "https://pub.r2.dev/renditions/1/1200.webp"
    )
