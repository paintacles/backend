"""Shipping price for a cart: ask the provider live, fall back to its saved rates.

Order of preference (the source is recorded on every order):
  recent       an identical question answered live within SHIPPING_QUOTE_CACHE_SECONDS
  live         the provider's own price for exactly this cart and address
  saved_rates  the provider's published rates (synced daily), only while fresh

Printify can refuse a destination (a 4xx): that is final, never a reason to fall back. A
provider that cannot be reached falls back; saved rates that are missing or stale then fail
closed (ShippingUnavailableError). A fee is never guessed.

This is the one provider read on the buyer's request path, a deliberate exception to
"catalog truth lives in our database", bounded by the timeout and cache below and made
explainable by the stored source and rule.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    shipping_max_age_hours,
    shipping_quote_cache_seconds,
    shipping_quote_timeout_seconds,
)
from core.logging import get_logger
from domains.fulfillment import repository
from domains.fulfillment.errors import DestinationNotServedError, ShippingUnavailableError
from domains.ops import service as ops_service
from shared.providers import (
    FulfillmentLine,
    ProviderLineUnmapped,
    ProviderRateLimited,
    Recipient,
    ShippingDestinationRejected,
    ShippingUnreachable,
)

log = get_logger("paintacles.shipping")

REST_OF_THE_WORLD = "REST_OF_THE_WORLD"
PROVIDER = "printify"


@dataclass(frozen=True)
class ShippingCost:
    usd_minor: int
    source: str  # live | recent | saved_rates
    rule: str  # plain-language explanation, stored with the order
    quoted_at: datetime
    production_days: int | None = None


# -- memory of recent live answers --------------------------------------------------------

_CACHE: dict[tuple, tuple[datetime, int]] = {}


def _cache_key(provider: str, lines: list[FulfillmentLine], recipient: Recipient) -> tuple:
    return (
        provider,
        recipient.country,
        recipient.postal_code,
        recipient.province or "",
        tuple(
            sorted(
                (
                    str((ln.provider_refs or {}).get("product_id", ln.sku)),
                    ln.provider_variant_id,
                    ln.quantity,
                )
                for ln in lines
            )
        ),
    )


def clear_cache() -> None:
    _CACHE.clear()


# -- saved rates (fallback) ----------------------------------------------------------------


def _group_key(line: FulfillmentLine) -> tuple[int, int] | None:
    refs = line.provider_refs or {}
    blueprint, provider = refs.get("blueprint_id"), refs.get("print_provider_id")
    if isinstance(blueprint, int) and isinstance(provider, int):
        return blueprint, provider
    return None


def _money(minor: int) -> str:
    return f"{minor // 100}.{minor % 100:02d}"


async def quote_from_saved_rates(
    db: AsyncSession, lines: list[FulfillmentLine], country: str, now: datetime
) -> ShippingCost:
    """Deterministic price from synced rates: per (blueprint, print provider) group the
    first unit costs the highest first-item rate among its profiles, every other unit its
    own additional-item rate; groups add up (never less than the provider bills per group)."""
    groups: dict[tuple[int, int], list[FulfillmentLine]] = {}
    for line in lines:
        key = _group_key(line)
        if key is None:
            raise ShippingUnavailableError(f"no provider references for {line.sku}")
        groups.setdefault(key, []).append(line)
    saved = await repository.profiles_for(db, PROVIDER, list(groups))
    oldest: datetime | None = None
    total = 0
    parts: list[str] = []
    handling: list[int] = []
    for key, group_lines in groups.items():
        rows = saved[key]
        if not rows:
            raise ShippingUnavailableError("no saved shipping rates for this product")
        synced = min(r.synced_at for r in rows)
        synced = synced if synced.tzinfo else synced.replace(tzinfo=now.tzinfo)
        oldest = synced if oldest is None else min(oldest, synced)
        units: list[tuple[int, int]] = []  # (first_item, additional_item) per unit
        for line in group_lines:
            variant = int(line.provider_variant_id)
            covering = [r for r in rows if variant in r.variant_ids]
            exact = [r for r in covering if country in r.countries]
            chosen = exact or [r for r in covering if REST_OF_THE_WORLD in r.countries]
            if not chosen:
                raise DestinationNotServedError(country, "no shipping rate covers it")
            best = max(chosen, key=lambda r: r.first_item_minor)
            units.extend([(best.first_item_minor, best.additional_item_minor)] * line.quantity)
        first = max(u[0] for u in units)
        rest = sorted(units, key=lambda u: u[0], reverse=True)[1:]
        group_total = first + sum(u[1] for u in rest)
        total += group_total
        parts.append(f"{len(units)} item(s): {_money(first)} + {len(rest)} more")
        handling += [r.handling_days for r in rows if r.handling_days is not None]
    assert oldest is not None
    if now - oldest > timedelta(hours=shipping_max_age_hours()):
        raise ShippingUnavailableError("saved shipping rates are out of date")
    return ShippingCost(
        usd_minor=total,
        source="saved_rates",
        rule=f"Printify standard to {country} (saved rates): " + "; ".join(parts),
        quoted_at=now,
        production_days=max(handling) if handling else None,
    )


# -- the one entry point -------------------------------------------------------------------


async def resolve_shipping_usd(
    db: AsyncSession,
    adapter: object,
    lines: list[FulfillmentLine],
    recipient: Recipient,
    now: datetime,
    *,
    use_cache: bool = True,
) -> ShippingCost:
    """Live (or remembered) provider price, else fresh saved rates, else an error."""
    quote = getattr(adapter, "quote_shipping", None)
    if quote is None:
        raise ShippingUnavailableError("this provider cannot quote shipping")
    provider = getattr(adapter, "name", PROVIDER)
    ttl = shipping_quote_cache_seconds()
    key = _cache_key(provider, lines, recipient)
    if use_cache and ttl:
        hit = _CACHE.get(key)
        if hit and now - hit[0] <= timedelta(seconds=ttl):
            return ShippingCost(
                usd_minor=hit[1],
                source="recent",
                rule=f"{provider} standard to {recipient.country} (answered {hit[0]:%H:%M:%S} UTC)",
                quoted_at=hit[0],
            )
    try:
        answer = await quote(lines, recipient, float(shipping_quote_timeout_seconds()))
    except ShippingDestinationRejected as exc:
        await ops_service.record_failure(
            db,
            "shipping.quote_rejected",
            f"{recipient.country}:{lines[0].sku}",
            str(exc),
            {"country": recipient.country, "skus": [ln.sku for ln in lines]},
        )
        raise DestinationNotServedError(
            recipient.country, "the provider does not serve it"
        ) from exc
    except ProviderLineUnmapped as exc:
        raise ShippingUnavailableError(str(exc)) from exc
    except (ShippingUnreachable, ProviderRateLimited) as exc:
        log.warning("shipping quote unreachable, using saved rates: %s", type(exc).__name__)
        return await quote_from_saved_rates(db, lines, recipient.country, now)
    if ttl:
        _CACHE[key] = (now, answer.amount_minor)
    days = await _production_days(db, lines)
    return ShippingCost(
        usd_minor=answer.amount_minor,
        source="live",
        rule=f"{provider} {answer.method} to {recipient.country} (live quote)",
        quoted_at=now,
        production_days=days,
    )


async def _production_days(db: AsyncSession, lines: list[FulfillmentLine]) -> int | None:
    keys = {k for k in (_group_key(ln) for ln in lines) if k is not None}
    if not keys:
        return None
    saved = await repository.profiles_for(db, PROVIDER, list(keys))
    days = [r.handling_days for rows in saved.values() for r in rows if r.handling_days is not None]
    return max(days) if days else None


# -- keeping saved rates current -----------------------------------------------------------


async def sync_profiles(db: AsyncSession, adapter: object, now: datetime, limit: int = 5) -> dict:
    """Refresh the saved rates of at most `limit` (blueprint, print provider) pairs, the
    least recently synced first. A pair that fails is recorded and skipped; rate limiting
    ends the batch; a failed fetch leaves the old rows untouched."""
    fetch = getattr(adapter, "fetch_shipping_profiles", None)
    if fetch is None:
        return {"synced": 0, "failed": 0, "skipped": "provider has no shipping rates"}
    pairs = await repository.printify_pairs(db)
    synced_at = await repository.last_synced(db, PROVIDER)
    order = sorted(pairs, key=lambda p: (synced_at.get(p) is not None, synced_at.get(p) or now, p))
    synced = failed = 0
    for blueprint_id, print_provider_id in order[:limit]:
        try:
            fetched = await fetch(blueprint_id, print_provider_id)
        except ProviderRateLimited:
            break
        except Exception as exc:  # noqa: BLE001 - one bad pair must not stop the batch
            await ops_service.record_failure(
                db,
                "shipping.sync",
                f"{blueprint_id}:{print_provider_id}",
                f"{type(exc).__name__}: {exc}",
                {"blueprint_id": blueprint_id, "print_provider_id": print_provider_id},
            )
            failed += 1
            continue
        await repository.replace_shipping_profiles(
            db, PROVIDER, blueprint_id, print_provider_id, fetched, now
        )
        synced += 1
    return {"synced": synced, "failed": failed, "pending": max(len(order) - limit, 0)}
