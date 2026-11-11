"""Fulfillment data access."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.fulfillment.models import (
    Fulfillment,
    OrderPrintFile,
    ProviderShippingProfile,
    ProviderVariantMap,
)
from shared.providers import ShippingProfiles


async def save(db: AsyncSession, *instances: object) -> None:
    db.add_all(instances)
    await db.flush()
    for instance in instances:
        await db.refresh(instance)


async def get_for_order(db: AsyncSession, order_id: UUID) -> Fulfillment | None:
    result = await db.execute(select(Fulfillment).where(Fulfillment.order_id == order_id))
    return result.scalar_one_or_none()


async def get_by_provider_id(
    db: AsyncSession, provider: str, provider_order_id: str
) -> Fulfillment | None:
    result = await db.execute(
        select(Fulfillment).where(
            Fulfillment.provider == provider,
            Fulfillment.provider_order_id == provider_order_id,
        )
    )
    return result.scalar_one_or_none()


async def get_map(db: AsyncSession, variant_id: UUID, provider: str) -> ProviderVariantMap | None:
    result = await db.execute(
        select(ProviderVariantMap).where(
            ProviderVariantMap.variant_id == variant_id,
            ProviderVariantMap.provider == provider,
        )
    )
    return result.scalar_one_or_none()


async def list_maps(db: AsyncSession, variant_ids: list[UUID]) -> list[ProviderVariantMap]:
    """All provider mappings for a set of variants in one query (publish gate)."""
    if not variant_ids:
        return []
    rows = await db.execute(
        select(ProviderVariantMap).where(ProviderVariantMap.variant_id.in_(variant_ids))
    )
    return list(rows.scalars())


async def upsert_map(
    db: AsyncSession,
    variant_id: UUID,
    provider: str,
    provider_variant_id: str,
    print_files: dict,
    provider_refs: dict | None = None,
) -> ProviderVariantMap:
    """Create or update a mapping. `provider_refs` is only written when given, so an
    admin editing print files never wipes what the provider sync recorded."""
    existing = await get_map(db, variant_id, provider)
    if existing is None:
        row = ProviderVariantMap(
            variant_id=variant_id,
            provider=provider,
            provider_variant_id=provider_variant_id,
            print_files=print_files,
            provider_refs=provider_refs or {},
        )
        await save(db, row)
        return row
    existing.provider_variant_id = provider_variant_id
    existing.print_files = print_files
    if provider_refs is not None:
        existing.provider_refs = provider_refs
    await save(db, existing)
    return existing


async def set_refs(db: AsyncSession, row: ProviderVariantMap, provider_refs: dict) -> bool:
    """Record provider refs on an existing mapping without touching print files.
    Returns whether anything changed (a no-op write is skipped)."""
    if (row.provider_refs or {}) == provider_refs:
        return False
    row.provider_refs = provider_refs
    await save(db, row)
    return True


async def replace_shipping_profiles(
    db: AsyncSession,
    provider: str,
    blueprint_id: int,
    print_provider_id: int,
    fetched: ShippingProfiles,
    synced_at: datetime,
) -> int:
    """Swap one (provider, blueprint, print provider)'s rates in the caller's transaction:
    a failed fetch never reaches here, so old rows survive it."""
    await db.execute(
        delete(ProviderShippingProfile).where(
            ProviderShippingProfile.provider == provider,
            ProviderShippingProfile.blueprint_id == blueprint_id,
            ProviderShippingProfile.print_provider_id == print_provider_id,
        )
    )
    for profile in fetched.profiles:
        db.add(
            ProviderShippingProfile(
                provider=provider,
                blueprint_id=blueprint_id,
                print_provider_id=print_provider_id,
                variant_ids=profile.variant_ids,
                countries=profile.countries,
                first_item_minor=profile.first_item_minor,
                additional_item_minor=profile.additional_item_minor,
                currency=profile.currency,
                handling_days=fetched.handling_days,
                synced_at=synced_at,
            )
        )
    await db.flush()
    return len(fetched.profiles)


async def profiles_for(
    db: AsyncSession, provider: str, pairs: list[tuple[int, int]]
) -> dict[tuple[int, int], list[ProviderShippingProfile]]:
    """Saved rates for several (blueprint, print provider) pairs in one query."""
    out: dict[tuple[int, int], list[ProviderShippingProfile]] = {pair: [] for pair in pairs}
    if not pairs:
        return out
    rows = await db.execute(
        select(ProviderShippingProfile).where(
            ProviderShippingProfile.provider == provider,
            ProviderShippingProfile.blueprint_id.in_({b for b, _ in pairs}),
            ProviderShippingProfile.print_provider_id.in_({p for _, p in pairs}),
        )
    )
    for row in rows.scalars():
        key = (row.blueprint_id, row.print_provider_id)
        if key in out:
            out[key].append(row)
    return out


async def last_synced(db: AsyncSession, provider: str) -> dict[tuple[int, int], datetime]:
    rows = await db.execute(
        select(
            ProviderShippingProfile.blueprint_id,
            ProviderShippingProfile.print_provider_id,
            func.max(ProviderShippingProfile.synced_at),
        )
        .where(ProviderShippingProfile.provider == provider)
        .group_by(ProviderShippingProfile.blueprint_id, ProviderShippingProfile.print_provider_id)
    )
    return {(b, p): at for b, p, at in rows.all()}


async def printify_pairs(db: AsyncSession) -> set[tuple[int, int]]:
    """Every (blueprint, print provider) our Printify mappings refer to."""
    rows = await db.execute(
        select(ProviderVariantMap.provider_refs).where(ProviderVariantMap.provider == "printify")
    )
    pairs: set[tuple[int, int]] = set()
    for (refs,) in rows.all():
        blueprint, provider = (
            (refs or {}).get("blueprint_id"),
            (refs or {}).get("print_provider_id"),
        )
        if isinstance(blueprint, int) and isinstance(provider, int):
            pairs.add((blueprint, provider))
    return pairs


async def list_for_orders(db: AsyncSession, order_ids: list[UUID]) -> dict[UUID, Fulfillment]:
    """Fulfillments for several orders in one query (order pages show tracking)."""
    if not order_ids:
        return {}
    rows = await db.execute(select(Fulfillment).where(Fulfillment.order_id.in_(order_ids)))
    return {f.order_id: f for f in rows.scalars()}


async def freeze_print_files(
    db: AsyncSession, lines: list[tuple[UUID, UUID]], provider: str
) -> None:
    """Freeze what fulfillment will print for an order, per (order_item_id, variant_id): a copy
    of the provider mapping for `provider` (the provider variant id, print-file URLs and
    provider refs), so editing the mapping later cannot change a sold order. Every line gets a
    snapshot, even when the mapping is missing (empty), so a missing or empty mapping at
    purchase stays missing and routing refuses it instead of quietly using whatever was added
    afterwards."""
    maps = {
        m.variant_id: m
        for m in await list_maps(db, [variant_id for _, variant_id in lines])
        if m.provider == provider
    }
    for order_item_id, variant_id in lines:
        mapping = maps.get(variant_id)
        db.add(
            OrderPrintFile(
                order_item_id=order_item_id,
                provider=provider,
                provider_variant_id=mapping.provider_variant_id if mapping else None,
                urls=[str(u) for u in (mapping.print_files or {}).get("urls", [])]
                if mapping
                else [],
                provider_refs=dict(mapping.provider_refs or {}) if mapping else {},
            )
        )
    await db.flush()


async def get_frozen_print_file(db: AsyncSession, order_item_id: UUID) -> OrderPrintFile | None:
    """The mapping data frozen onto an order line, or None for an order created before
    snapshots existed (those route from the live mapping)."""
    result = await db.execute(
        select(OrderPrintFile).where(OrderPrintFile.order_item_id == order_item_id)
    )
    return result.scalar_one_or_none()


async def clear_print_file_urls(db: AsyncSession, order_id: UUID) -> int:
    """Empty the design file addresses frozen onto an order's lines. The one exception to a
    snapshot never changing: when an event product is retired its design must not be kept. The
    provider variant id and refs stay (they hold no design). Returns how many lines held
    addresses."""
    from domains.orders.models import OrderItem

    rows = (
        await db.execute(
            select(OrderPrintFile)
            .join(OrderItem, OrderItem.id == OrderPrintFile.order_item_id)
            .where(OrderItem.order_id == order_id)
        )
    ).scalars()
    cleared = 0
    for row in rows:
        if row.urls:
            row.urls = []
            cleared += 1
    await db.flush()
    return cleared
