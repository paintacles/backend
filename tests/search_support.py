"""Seed helpers for the search tests: products are inserted directly (no HTTP) so a test can
set exactly the title, tags, description, variants and age it cares about."""

import uuid
from datetime import UTC, datetime, timedelta

from domains.catalog.models import CurrencyRate, Product, ProductStatus, Variant

P = "/api/v1/catalog"


def variant(price=2000, *, compare_at=None, options=None, **flags) -> Variant:
    attrs = dict(flags)
    if options is not None:
        attrs["options"] = options
    return Variant(
        sku=f"V-{uuid.uuid4().hex[:10]}",
        title="v",
        price_minor=price,
        compare_at_minor=compare_at,
        attributes=attrs,
    )


async def product(
    db,
    title,
    *,
    tags=None,
    description=None,
    status=ProductStatus.ACTIVE,
    variants=None,
    age_days=1,
) -> Product:
    made = Product(
        slug=f"p-{uuid.uuid4().hex[:10]}",
        title=title,
        description=description,
        status=status,
        metafields={} if tags is None else {"tags": tags},
        created_at=datetime.now(UTC) - timedelta(days=age_days),
        variants=list(variants if variants is not None else [variant()]),
    )
    for position, each in enumerate(made.variants):
        each.position = position
    db.add(made)
    await db.flush()
    return made


async def rate(db, currency="NGN", per_usd="1500", step=1, age_hours=0) -> None:
    from decimal import Decimal

    row = CurrencyRate(
        currency=currency, per_usd=Decimal(per_usd), round_step_minor=step, updated_by="test"
    )
    db.add(row)
    await db.flush()
    if age_hours:
        row.updated_at = datetime.now(UTC) - timedelta(hours=age_hours)
        await db.flush()


async def titles(client, **params) -> list[str]:
    reply = await client.get(f"{P}/search", params=params)
    assert reply.status_code == 200, reply.text[:300]
    return [item["title"] for item in reply.json()["items"]]
