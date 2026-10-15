"""Selling below production cost: caught at publish, in sync reports, and in the review queue.

Printify's retail "price" is what the merchant set; "cost" is what it charges to
make and ship. Nothing compared the two, so a provider cost rise could silently
turn every sale into a loss.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from domains.admin import service as admin_service
from domains.catalog import printify_sync, rules
from domains.catalog.models import Product, ProductStatus, Variant
from tests.support import map_variant

P = "/api/v1/catalog"
RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)


def _variant(price: int, **attrs) -> Variant:
    return Variant(
        id=uuid.uuid4(), sku=f"S-{uuid.uuid4().hex[:6]}", title="M", price_minor=price,
        attributes=attrs, position=0,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("price", "attrs", "below"),
    [
        (2500, {"cost_minor": 3000}, True),  # loses money on every sale
        (3000, {"cost_minor": 3000}, True),  # break-even still loses the payment fee
        (3001, {"cost_minor": 3000}, False),
        (100, {}, False),  # unknown cost: we cannot say
        (100, {"cost_minor": 0}, False),
        (100, {"cost_minor": True}, False),  # a bool is not a cost
        (100, {"cost_minor": "3000"}, False),
    ],
)
def test_is_below_cost(price, attrs, below):
    assert rules.is_below_cost(_variant(price, **attrs)) is below


async def _product(client, admin) -> tuple[str, str]:
    slug = f"cg-{uuid.uuid4().hex[:8]}"
    r = await client.post(
        f"{P}/products",
        json={
            "slug": slug,
            "title": "T",
            "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": 2500}],
        },
        headers=admin,
    )
    pid, vid = r.json()["id"], r.json()["variants"][0]["id"]
    await map_variant(client, admin, vid)
    return pid, vid


async def test_publish_refuses_a_variant_priced_at_or_below_cost(client, admin_headers, db):
    pid, vid = await _product(client, admin_headers)
    variant = await db.get(Variant, UUID(vid))
    variant.attributes = {"cost_minor": 3000}
    await db.flush()

    r = await client.post(f"{P}/products/{pid}/publish", headers=admin_headers)
    assert r.status_code == 409 and r.json()["error"]["code"] == "product_not_sellable"
    reasons = r.json()["error"]["meta"]["reasons"]
    assert any("at or below production cost" in x and "cost 3000" in x for x in reasons)
    got = await client.get(f"{P}/products/{pid}", headers=admin_headers)
    assert got.json()["status"] == "draft"

    variant.price_minor = 3500
    await db.flush()
    assert (
        await client.post(f"{P}/products/{pid}/publish", headers=admin_headers)
    ).status_code == 200


async def test_variants_with_unknown_cost_publish_normally(client, admin_headers):
    pid, _ = await _product(client, admin_headers)
    r = await client.post(f"{P}/products/{pid}/publish", headers=admin_headers)
    assert r.status_code == 200


async def test_sync_reports_how_many_variants_lose_money(db):
    raw = json.loads(RAW.read_text())
    enabled = [v for v in raw["variants"] if v["is_enabled"]]
    for v in enabled[:3]:
        v["price"] = v["cost"]  # break-even
    product, report = await printify_sync.import_printify_product(db, raw, None)
    assert report["below_cost"] == 3

    from domains.catalog import service as catalog_service

    fresh = await catalog_service.get_by_id(db, product.id)
    again = await printify_sync.apply_content_sync(db, fresh, raw, None)
    assert again["unchanged"] is True and again["below_cost"] == 3

    # A provider cost rise on one more variant shows up in the very next sync.
    raised = json.loads(json.dumps(raw))
    target = next(v for v in raised["variants"] if v["id"] == enabled[5]["id"])
    target["cost"] = target["price"] + 100
    fresh = await catalog_service.get_by_id(db, product.id)
    changed = await printify_sync.apply_content_sync(db, fresh, raised, None)
    assert changed["unchanged"] is False and changed["below_cost"] == 4


def _bulk(n: int, start: datetime, **attrs) -> list[Product]:
    out = []
    for i in range(n):
        product = Product(
            slug=f"rq-{uuid.uuid4().hex[:10]}",
            title="B",
            status=ProductStatus.ACTIVE,
            metafields={},
            created_at=start + timedelta(seconds=i),
        )
        product.variants = [
            Variant(
                sku=f"RQ-{uuid.uuid4().hex[:10]}", title="M", price_minor=1000, attributes=attrs
            )
        ]
        out.append(product)
    return out


async def test_review_queue_reports_below_cost_products(db):
    product = _bulk(1, datetime(2026, 1, 1, tzinfo=UTC), cost_minor=1000)[0]
    db.add(product)
    await db.flush()
    items = await admin_service.review_queue(db)
    flagged = [i for i in items if i.kind == "below_cost"]
    assert [i.product_id for i in flagged] == [product.id]
    assert "1 variant(s) priced at or below production cost" in flagged[0].detail


async def test_review_queue_scans_the_whole_catalog_not_the_newest_hundred(db):
    base = datetime(2026, 1, 1, tzinfo=UTC)
    oldest = _bulk(1, base, cost_minor=1000, provider_price_minor=1200)[0]  # drift AND loss
    clean = _bulk(250, base + timedelta(days=1))  # 250 newer, healthy products
    db.add_all([oldest, *clean])
    await db.flush()

    items = await admin_service.review_queue(db)
    kinds = {i.kind: [x for x in items if x.kind == i.kind] for i in items}
    assert [i.product_id for i in kinds["price_drift"]] == [oldest.id]
    assert [i.product_id for i in kinds["below_cost"]] == [oldest.id]
    assert "queue_truncated" not in kinds


async def test_review_queue_caps_each_kind_and_says_what_it_left_out(db):
    db.add_all(_bulk(205, datetime(2026, 1, 1, tzinfo=UTC), provider_price_minor=1200))
    await db.flush()
    items = await admin_service.review_queue(db)
    drift = [i for i in items if i.kind == "price_drift"]
    assert len(drift) == admin_service.MAX_CATALOG_ITEMS_PER_KIND == 200
    truncated = [i for i in items if i.kind == "queue_truncated"]
    assert len(truncated) == 1 and "5 more price_drift" in truncated[0].detail


async def test_archived_products_are_not_nagged_about(db):
    product = _bulk(1, datetime(2026, 1, 1, tzinfo=UTC), cost_minor=1000)[0]
    product.status = ProductStatus.ARCHIVED
    db.add(product)
    await db.flush()
    assert [i for i in await admin_service.review_queue(db) if i.kind == "below_cost"] == []
