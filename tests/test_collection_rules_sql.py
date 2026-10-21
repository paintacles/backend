"""The SQL a rule compiles to must select exactly the products the reference evaluator does.

collection_rules.matcher is what a rule means; collection_rules.sql_clause is what serves
reads. They are separate implementations, so this suite seeds a catalog full of awkward data
(LIKE wildcards in titles, tags that are padded, mis-cased, absent or not a list, variants
nobody can buy, dates on the boundary) and demands identical answers for every field and
operator. It runs on SQLite by default and on Postgres under PAINT_TEST_DB_URL.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from domains.catalog import collection_rules, gifting
from domains.catalog.models import Product, ProductStatus, Variant
from domains.catalog.schemas import CollectionRule

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _variant(price, *, compare_at=None, options=None, **flags) -> Variant:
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


def _product(title, *, tags="absent", age_days=1, variants=(), status=ProductStatus.ACTIVE):
    metafields = {} if tags == "absent" else {"tags": tags}
    product = Product(
        slug=f"p-{uuid.uuid4().hex[:10]}",
        title=title,
        status=status,
        metafields=metafields,
        created_at=NOW - timedelta(days=age_days),
        variants=list(variants),
    )
    for position, variant in enumerate(product.variants):
        variant.position = position
    return product


def _catalog() -> list[Product]:
    return [
        _product(
            "Summer Tee",
            tags=["Summer", "beach"],
            age_days=5,
            variants=[_variant(2500, options={"Size": "Medium", "Color": "Red"})],
        ),
        _product(
            "100% Cotton_Tee",
            tags=["  summer  "],
            age_days=40,
            variants=[_variant(1500, compare_at=2000, options={"Size": "Large"})],
        ),
        _product(
            "Winter Parka",
            tags=["winter"],
            age_days=30,  # exactly on the age_days boundary
            variants=[_variant(9000, options={"Size": "LARGE", "Color": "Blue"})],
        ),
        _product("Untagged Print", variants=[_variant(4000)]),
        _product("String Tags", tags="summer", variants=[_variant(1000)]),
        _product("Odd Tags", tags=[1, "x", None], variants=[_variant(1200)]),
        _product("Withdrawn Only", tags=["summer"], variants=[_variant(900, listed=False)]),
        _product(
            "Retired And Out",
            variants=[
                _variant(800, provider_enabled=False),
                _variant(700, provider_available=False),
            ],
        ),
        _product("Free Print", variants=[_variant(0), _variant(3000)]),
        _product("No Variants Yet", tags=["summer"]),
        _product(
            "Cheap Hidden Dear Shown",
            variants=[_variant(500, listed=False), _variant(3000)],
        ),
        _product(
            "Not Really On Sale",
            variants=[_variant(2000, compare_at=2000), _variant(2200, compare_at=1500)],
        ),
        _product(
            "Mixed Sale",
            age_days=0,
            variants=[_variant(1800, compare_at=2400, listed=False), _variant(1900)],
        ),
        _product("Gift Mug", tags=["mug", gifting.GIFT_TAG], variants=[_variant(1800)]),
        _product("Only The Gift Tag", tags=[gifting.GIFT_TAG], variants=[_variant(2200)]),
        _product(
            "Draft Summer",
            tags=["summer"],
            age_days=2,
            status=ProductStatus.DRAFT,
            variants=[_variant(2500)],
        ),
    ]


def _c(field, op, value, name=None):
    cond = {"field": field, "op": op, "value": value}
    if name is not None:
        cond["name"] = name
    return cond


CONDITIONS = [
    _c("title", "contains", "tee"),
    _c("title", "contains", "100%"),  # a literal percent sign, not a wildcard
    _c("title", "contains", "n_t"),  # a literal underscore, not a single-character wildcard
    _c("title", "contains", "\\"),
    _c("title", "not_contains", "tee"),
    _c("title", "equals", "summer tee"),
    _c("title", "equals", "SUMMER TEE"),
    _c("title", "starts_with", "sum"),
    _c("title", "starts_with", "100%"),
    _c("tag", "equals", "summer"),
    _c("tag", "equals", "SUMMER"),
    _c("tag", "equals", "x"),
    _c("tag", "equals", "1"),
    _c("tag", "not_equals", "summer"),
    _c("tag", "not_equals", "winter"),
    _c("option", "equals", "large", "Size"),
    _c("option", "equals", "Medium", "Size"),
    _c("option", "equals", "red", "Color"),
    _c("option", "equals", "large", "Colour"),  # no such option anywhere
    _c("price_minor", "gte", 2000),
    _c("price_minor", "lte", 2000),
    _c("price_minor", "gte", 0),
    _c("price_minor", "lte", 0),
    _c("price_minor", "lte", 1000),
    _c("age_days", "lte", 30),
    _c("age_days", "gte", 30),
    _c("age_days", "lte", 0),
    _c("age_days", "gte", 3650),
    _c("on_sale", "is", True),
    _c("on_sale", "is", False),
    _c("available", "is", True),
    _c("available", "is", False),
    _c("gift", "is", True),
    _c("gift", "is", False),
]

COMBINATIONS = [
    {"match": "all", "conditions": [CONDITIONS[0], CONDITIONS[9]]},
    {"match": "any", "conditions": [CONDITIONS[0], CONDITIONS[9]]},
    {"match": "all", "conditions": [CONDITIONS[19], CONDITIONS[28], CONDITIONS[24]]},
    {"match": "any", "conditions": [CONDITIONS[22], CONDITIONS[31], CONDITIONS[15]]},
    {"match": "all", "conditions": [CONDITIONS[13], CONDITIONS[30], CONDITIONS[20]]},
    {"match": "any", "conditions": CONDITIONS[:10]},
]

RULES = [{"match": "all", "conditions": [c]} for c in CONDITIONS] + COMBINATIONS


def _label(rule):
    return (
        rule["match"]
        + ":"
        + " & ".join(
            f"{c['field']} {c['op']} {c['value']!r}" + (f" [{c['name']}]" if "name" in c else "")
            for c in rule["conditions"]
        )
    )


@pytest.mark.parametrize("rule", RULES, ids=_label)
async def test_sql_selects_what_the_reference_matches(db, rule):
    db.add_all(_catalog())
    await db.flush()

    parsed = CollectionRule.model_validate(rule)
    dialect = db.get_bind().dialect.name
    clause = collection_rules.sql_clause(parsed, dialect, NOW)
    by_sql = set((await db.execute(select(Product.title).where(clause))).scalars())

    products = (
        (await db.execute(select(Product).options(selectinload(Product.variants)))).scalars().all()
    )
    matches = collection_rules.matcher(rule, NOW)
    by_reference = {p.title for p in products if matches(p)}

    assert by_sql == by_reference, _label(rule)


async def test_the_seeded_catalog_splits_under_most_rules(db):
    """Guard the guard: a rule that matches everything or nothing proves little, so most
    of the rules above must pick out some products and leave others."""
    db.add_all(_catalog())
    await db.flush()
    products = (
        (await db.execute(select(Product).options(selectinload(Product.variants)))).scalars().all()
    )
    splitting = 0
    for rule in RULES:
        matches = collection_rules.matcher(rule, NOW)
        hits = sum(1 for p in products if matches(p))
        splitting += 0 < hits < len(products)
    assert splitting >= len(RULES) - 6


async def test_an_unparseable_stored_rule_selects_nothing(db):
    db.add_all(_catalog())
    await db.flush()
    clause = collection_rules.stored_clause({"junk": True}, db.get_bind().dialect.name, NOW)
    assert (await db.execute(select(Product.id).where(clause))).first() is None
    assert collection_rules.stored_clause(None, "sqlite", NOW) is None
