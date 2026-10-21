"""Smart-collection rules, in two forms that must agree.

`matcher` is the reference: a product and a rule in, a bool out, in plain Python. It is
what a rule MEANS. `sql_clause` compiles the same rule to a WHERE clause so the database
filters and pages the catalog; that is what serves reads. The test-suite runs both over one
seeded catalog and requires identical answers, so a change to either form that drifts from
the other fails there, not in production.

The grammar is deliberately small and closed (see schemas.CollectionRule) so a rule can
never reach arbitrary data or code: every operand reaches SQL as a bound parameter. A stored
rule that no longer parses (written before rules were validated) matches nothing instead of
everything.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql.elements import ColumnElement

from domains.catalog import gifting, rules
from domains.catalog.models import Product, Variant
from domains.catalog.schemas import CollectionCondition, CollectionRule

log = logging.getLogger("paintacles.collections")

# What str.strip() removes from a tag, as far as the database can reproduce it.
_TAG_STRIP = " \t\r\n"


def parse(rule: dict | None) -> CollectionRule | None:
    if rule is None:
        return None
    try:
        return CollectionRule.model_validate(rule)
    except ValidationError:
        log.warning("stored collection rule no longer parses; it matches nothing")
        return None


# --- reference semantics (Python) ---------------------------------------------------------


def _sellable(product: Product) -> list[Variant]:
    return [v for v in product.variants if rules.is_sellable(v)]


def _lowest_sellable_price(product: Product) -> int | None:
    prices = [v.price_minor for v in _sellable(product)]
    return min(prices) if prices else None


def _tags(product: Product) -> set[str]:
    raw = (product.metafields or {}).get("tags", [])
    return {str(t).strip().lower() for t in raw} if isinstance(raw, list) else set()


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _option(variant: Variant, name: str) -> str | None:
    options = (variant.attributes or {}).get("options")
    value = options.get(name) if isinstance(options, dict) else None
    return value if isinstance(value, str) else None


def _test(product: Product, cond: CollectionCondition, now: datetime) -> bool:
    field, op, value = cond.field, cond.op, cond.value
    if field == "title":
        title, needle = product.title.lower(), str(value).lower()
        if op == "contains":
            return needle in title
        if op == "not_contains":
            return needle not in title
        if op == "equals":
            return title == needle
        return title.startswith(needle)
    if field == "tag":
        has = str(value).strip().lower() in _tags(product)
        return has if op == "equals" else not has
    if field == "option":
        wanted = str(value).lower()
        return any(
            (found := _option(v, cond.name or "")) is not None and found.lower() == wanted
            for v in _sellable(product)
        )
    if field == "price_minor":
        price = _lowest_sellable_price(product)
        if price is None:
            return False  # nothing to buy, so no price to compare
        return price >= int(value) if op == "gte" else price <= int(value)
    if field == "age_days":
        edge = now - timedelta(days=int(value))
        created = _utc(product.created_at)
        return created >= edge if op == "lte" else created <= edge
    if field == "on_sale":
        sale = any(
            v.compare_at_minor is not None and v.compare_at_minor > v.price_minor
            for v in _sellable(product)
        )
        return sale == value
    if field == "gift":
        return (gifting.GIFT_TAG in _tags(product)) == value
    return bool(_sellable(product)) == value  # available


def matcher(rule: dict, now: datetime | None = None) -> Callable[[Product], bool]:
    """Compile a stored rule once, evaluate it against many products (variants loaded)."""
    parsed = parse(rule)
    if parsed is None:
        return lambda product: False
    moment = now or datetime.now(UTC)
    combine = all if parsed.match == "all" else any
    return lambda product: combine(_test(product, c, moment) for c in parsed.conditions)


# --- the same rules as SQL ----------------------------------------------------------------


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _flag(key: str) -> ColumnElement[bool]:
    """A variant attribute flag that defaults to true when absent (see rules.is_listed)."""
    return sa.func.coalesce(Variant.attributes[key].as_boolean(), sa.true())


def sellable_flags() -> ColumnElement[bool]:
    """rules.is_sellable for USD, about a Variant row alone."""
    return sa.and_(
        Variant.price_minor >= 1,
        _flag("listed"),
        _flag("provider_enabled"),
        _flag("provider_available"),
    )


def _sellable_variant() -> ColumnElement[bool]:
    """rules.is_sellable for USD, for a variant of the enclosing Product row."""
    return sa.and_(Variant.product_id == Product.id, sellable_flags())


def _has_sellable(*extra: ColumnElement[bool]) -> ColumnElement[bool]:
    return sa.exists().where(_sellable_variant(), *extra)


def has_sellable_variant() -> ColumnElement[bool]:
    """The product has a variant that can be bought (the `available` rule), for search ranking."""
    return _has_sellable()


def on_sale_clause() -> ColumnElement[bool]:
    """Some buyable variant is marked down (the `on_sale` rule)."""
    return _has_sellable(
        Variant.compare_at_minor.is_not(None), Variant.compare_at_minor > Variant.price_minor
    )


def lowest_sellable_price() -> ColumnElement[int]:
    """The cheapest buyable variant's USD price, correlated to the enclosing Product row."""
    return sa.select(sa.func.min(Variant.price_minor)).where(_sellable_variant()).scalar_subquery()


class _Compiler:
    def __init__(self, dialect: str, now: datetime) -> None:
        self.dialect = dialect
        self.now = now
        self._serial = 0

    def _next(self) -> int:
        self._serial += 1
        return self._serial

    def _has_tag(self, tag: str) -> ColumnElement[bool]:
        """Some metafields.tags entry equals `tag` after strip + lower, like _tags()."""
        n = self._next()
        wanted = tag.strip().lower()
        if self.dialect == "postgresql":
            tags = Product.metafields["tags"]
            source = sa.case(
                (sa.func.jsonb_typeof(tags) == "array", tags),
                else_=sa.cast(sa.literal("[]"), JSONB),
            )
            item = sa.func.jsonb_array_elements_text(source).column_valued(f"tag_{n}")
            return (
                sa.select(item)
                .where(sa.func.lower(sa.func.btrim(item, _TAG_STRIP)) == wanted)
                .exists()
            )
        items = sa.func.json_each(Product.metafields, "$.tags").table_valued(
            "value", name=f"tag_{n}"
        )
        return (
            sa.exists()
            .select_from(items)
            .where(
                sa.func.json_type(Product.metafields, "$.tags") == "array",
                sa.func.lower(sa.func.trim(sa.cast(items.c.value, sa.String), _TAG_STRIP))
                == wanted,
            )
        )

    def condition(self, cond: CollectionCondition) -> ColumnElement[bool]:
        field, op, value = cond.field, cond.op, cond.value
        if field == "title":
            title, needle = sa.func.lower(Product.title), str(value).lower()
            if op == "equals":
                return title == needle
            escaped = _like_escape(needle)
            if op == "starts_with":
                return title.like(f"{escaped}%", escape="\\")
            like = title.like(f"%{escaped}%", escape="\\")
            return like if op == "contains" else sa.not_(like)
        if field == "tag":
            has = self._has_tag(str(value))
            return has if op == "equals" else sa.not_(has)
        if field == "option":
            found = sa.func.lower(Variant.attributes[("options", cond.name)].as_string())
            return _has_sellable(found == str(value).lower())
        if field == "price_minor":
            lowest = lowest_sellable_price()
            test = lowest >= int(value) if op == "gte" else lowest <= int(value)
            return sa.func.coalesce(test, sa.false())  # no sellable variant: no price, no match
        if field == "age_days":
            edge = self.now - timedelta(days=int(value))
            return Product.created_at >= edge if op == "lte" else Product.created_at <= edge
        if field == "on_sale":
            sale = on_sale_clause()
            return sale if value else sa.not_(sale)
        if field == "gift":
            gift = self._has_tag(gifting.GIFT_TAG)
            return gift if value else sa.not_(gift)
        available = _has_sellable()  # available
        return available if value else sa.not_(available)


def sql_clause(
    rule: CollectionRule, dialect: str, now: datetime | None = None
) -> ColumnElement[bool]:
    """The rule as a WHERE clause over Product (not aliased; subqueries correlate to it)."""
    compiler = _Compiler(dialect, now or datetime.now(UTC))
    parts = [compiler.condition(c) for c in rule.conditions]
    return sa.and_(*parts) if rule.match == "all" else sa.or_(*parts)


def stored_clause(
    rule: dict | None, dialect: str, now: datetime | None = None
) -> ColumnElement[bool] | None:
    """The clause for a stored rule: None for a manual collection, false() for one that no
    longer parses (it matches nothing, never everything)."""
    if rule is None:
        return None
    parsed = parse(rule)
    return sa.false() if parsed is None else sql_clause(parsed, dialect, now)
