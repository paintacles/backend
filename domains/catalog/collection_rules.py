"""Smart-collection rule evaluation. Pure: a product and a rule in, a bool out.

The grammar is deliberately small and closed (see schemas.CollectionRule) so a
rule can never reach arbitrary data or code. A stored rule that no longer parses
(written before rules were validated) matches nothing instead of everything.
"""

import logging
from collections.abc import Callable

from pydantic import ValidationError

from domains.catalog import rules
from domains.catalog.models import Product
from domains.catalog.schemas import CollectionCondition, CollectionRule

log = logging.getLogger("paintacles.collections")


def _lowest_sellable_price(product: Product) -> int | None:
    prices = [v.price_minor for v in product.variants if rules.is_sellable(v)]
    return min(prices) if prices else None


def _tags(product: Product) -> set[str]:
    raw = (product.metafields or {}).get("tags", [])
    return {str(t).strip().lower() for t in raw} if isinstance(raw, list) else set()


def _test(product: Product, cond: CollectionCondition) -> bool:
    if cond.field == "title":
        title, value = product.title.lower(), str(cond.value).lower()
        if cond.op == "contains":
            return value in title
        if cond.op == "equals":
            return title == value
        return title.startswith(value)
    if cond.field == "tag":
        return str(cond.value).strip().lower() in _tags(product)
    price = _lowest_sellable_price(product)
    if price is None:
        return False  # nothing to buy, so no price to compare
    return price >= int(cond.value) if cond.op == "gte" else price <= int(cond.value)


def parse(rule: dict | None) -> CollectionRule | None:
    if rule is None:
        return None
    try:
        return CollectionRule.model_validate(rule)
    except ValidationError:
        log.warning("stored collection rule no longer parses; it matches nothing")
        return None


def matcher(rule: dict) -> Callable[[Product], bool]:
    """Compile a stored rule once, evaluate it against many products."""
    parsed = parse(rule)
    if parsed is None:
        return lambda product: False
    combine = all if parsed.match == "all" else any
    return lambda product: combine(_test(product, c) for c in parsed.conditions)
