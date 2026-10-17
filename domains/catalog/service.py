"""Catalog business logic: identity conflicts, status machine, publish gate, variant order.

No HTTP concepts here — domain exceptions only. The create path holds no
other pending writes, so an IntegrityError rollback is safe: it discards
only this unit. Pre-checks give friendly errors fast; the catch guards the
check-then-insert race.
"""

import time
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import collection_rules, image_service, repository, rules
from domains.catalog.errors import (
    BelowCostError,
    CollectionIsSmartError,
    CollectionNotFoundError,
    IllegalStatusTransitionError,
    ImageVariantMismatchError,
    InvalidVariantError,
    MemberNotFoundError,
    PositionConflictError,
    PriceChangeUnconfirmedError,
    ProductArchivedError,
    ProductNotFoundError,
    ProductNotSellableError,
    ProviderOwnedFieldError,
    SkuConflictError,
    SlugConflictError,
    VariantNotDeletableError,
    VariantNotFoundError,
    VariantOrderMismatchError,
)
from domains.catalog.models import (
    Collection,
    CollectionMember,
    Product,
    ProductImage,
    ProductStatus,
    Variant,
    VariantPriceChange,
)
from domains.catalog.schemas import (
    MAX_ATTRIBUTES_BYTES,
    CollectionCreate,
    ImageCreate,
    ProductCreate,
    ProductUpdate,
    VariantAdd,
    VariantCreate,
    VariantUpdate,
    _json_size,
)

# Allowed status moves. Archived is terminal; active products are never
# deleted (only drafts) because fulfilled history must stay explainable.
TRANSITIONS: dict[ProductStatus, set[ProductStatus]] = {
    ProductStatus.DRAFT: {ProductStatus.ACTIVE, ProductStatus.ARCHIVED},
    ProductStatus.ACTIVE: {ProductStatus.ARCHIVED},
    ProductStatus.ARCHIVED: set(),
}


def _build_variants(data: list[VariantCreate]) -> list[Variant]:
    skus = [v.sku for v in data]
    if len(set(skus)) != len(skus):
        # The DB pre-check cannot see duplicates inside one payload.
        raise SkuConflictError(next(k for k in skus if skus.count(k) > 1))
    positions = [v.position for v in data]
    if len(set(positions)) != len(positions):
        dup = next(p for p in positions if positions.count(p) > 1)
        raise PositionConflictError(dup)
    return [
        Variant(
            sku=v.sku,
            title=v.title,
            price_minor=v.price_minor,
            compare_at_minor=v.compare_at_minor,
            attributes=dict(v.attributes),
            position=v.position,
        )
        for v in data
    ]


async def create(db: AsyncSession, data: ProductCreate) -> Product:
    if await repository.slug_exists(db, data.slug):
        raise SlugConflictError(data.slug)
    taken = await repository.skus_exist(db, [v.sku for v in data.variants])
    if taken:
        raise SkuConflictError(min(taken))
    product = Product(
        slug=data.slug,
        title=data.title,
        description=data.description,
        metafields=dict(data.metafields),
        variants=_build_variants(data.variants),
    )
    try:
        await repository.save(db, product)
    except IntegrityError as exc:
        await db.rollback()
        # A race lost on either unique key lands here; name the one that is
        # actually taken instead of blaming the slug for everything.
        if await repository.slug_exists(db, data.slug):
            raise SlugConflictError(data.slug) from exc
        taken_now = await repository.skus_exist(db, [v.sku for v in data.variants])
        if taken_now:
            raise SkuConflictError(min(taken_now)) from exc
        raise
    # Fresh instances carry no loaded relationships; refresh explicitly so
    # response serialization never triggers lazy IO outside async context.
    await db.refresh(product, attribute_names=["variants", "images"])
    return product


async def get_by_id(db: AsyncSession, product_id: UUID, *, for_update: bool = False) -> Product:
    product = await repository.get_product(db, product_id, for_update=for_update)
    if product is None:
        raise ProductNotFoundError(product_id)
    return product


async def get_by_slug(db: AsyncSession, slug: str) -> Product:
    product = await repository.get_product_by_slug(db, slug)
    if product is None:
        raise ProductNotFoundError(slug)
    return product


async def list_products(
    db: AsyncSession,
    page: int,
    page_size: int,
    status: ProductStatus | None = None,
    has_artwork: bool | None = None,
) -> tuple[list[Product], int]:
    return await repository.list_products(
        db, page_size, (page - 1) * page_size, status, has_artwork
    )


async def update(db: AsyncSession, product_id: UUID, data: ProductUpdate) -> Product:
    # Row lock: the metafield merge below is read-modify-write and sync writes
    # the same JSON column.
    product = await get_by_id(db, product_id, for_update=True)
    # Slug is identity: immutable after creation, never silently rewritten.
    if data.title is not None:
        product.title = data.title
    # Explicit null clears the description; an absent key leaves it alone.
    if "description" in data.model_fields_set:
        product.description = data.description
    if data.metafields is not None:
        # Merge-patch on top-level keys: absent keys survive (sync-written options,
        # size guide, tags are not erased by an unrelated edit), null deletes a key.
        # Sync-owned keys cannot appear in the payload (schema rejects them).
        merged = dict(product.metafields or {})
        for key, value in data.metafields.items():
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = value
        product.metafields = merged
    await repository.save(db, product)
    return product


def _utc(moment: datetime) -> datetime:
    """Rows read back from SQLite are naive while in-session ones are aware; compare in UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def _readiness_reasons(db: AsyncSession, variants: list[Variant]) -> list[str]:
    """Why these variants must not be sold yet (empty list: ready).

    Each needs a provider mapping with print files (except the `test` provider,
    mirroring fulfillment.route) and a price above its known production cost.
    One bulk query regardless of how many variants.
    """
    from domains.fulfillment import repository as fulfillment_repo

    reasons: list[str] = []
    below_cost = [v for v in variants if rules.is_below_cost(v)]
    if below_cost:
        shown = ", ".join(
            f"{v.sku} (price {v.price_minor}, cost {rules.cost_minor(v)})" for v in below_cost[:10]
        )
        more = f" (+{len(below_cost) - 10} more)" if len(below_cost) > 10 else ""
        reasons.append(f"priced at or below production cost: {shown}{more}")
    maps = await fulfillment_repo.list_maps(db, [v.id for v in variants])
    ready = {
        m.variant_id for m in maps if m.provider == "test" or (m.print_files or {}).get("urls")
    }
    unmapped = [v.sku for v in variants if v.id not in ready]
    if unmapped:
        shown = ", ".join(unmapped[:10])
        more = f" (+{len(unmapped) - 10} more)" if len(unmapped) > 10 else ""
        reasons.append(f"no provider mapping with print files for: {shown}{more}")
    return reasons


async def _assert_sellable(db: AsyncSession, product: Product) -> None:
    """Publish gate: going live must not create orders we cannot fulfill.

    Needs at least one sellable variant (rules.is_sellable), and every sellable
    variant must pass the readiness checks above.
    """
    sellable = [v for v in product.variants if rules.is_sellable(v)]
    reasons: list[str] = []
    if not sellable:
        reasons.append("no sellable variant (needs a listed, available variant priced above 0)")
    reasons.extend(await _readiness_reasons(db, sellable))
    if reasons:
        raise ProductNotSellableError(reasons)


async def transition(db: AsyncSession, product_id: UUID, to: ProductStatus) -> Product:
    # Row lock: without it a concurrent publish and archive both read DRAFT and
    # the last write wins, which could reactivate an archived (terminal) product.
    product = await get_by_id(db, product_id, for_update=True)
    if to not in TRANSITIONS[product.status]:
        raise IllegalStatusTransitionError(product.status.value, to.value)
    if to == ProductStatus.ACTIVE:
        await _assert_sellable(db, product)
    product.status = to
    await repository.save(db, product)
    return product


async def delete_draft(db: AsyncSession, product_id: UUID) -> None:
    product = await get_by_id(db, product_id, for_update=True)
    if product.status != ProductStatus.DRAFT:
        raise IllegalStatusTransitionError(product.status.value, "deleted")
    await repository.delete(db, product)


async def add_image(db: AsyncSession, product_id: UUID, data: ImageCreate) -> ProductImage:
    product = await get_by_id(db, product_id)
    if data.variant_id is not None and all(v.id != data.variant_id for v in product.variants):
        raise ImageVariantMismatchError(data.variant_id)
    image = ProductImage(
        product_id=product.id,
        variant_id=data.variant_id,
        url=data.url,
        alt=data.alt,
        position=data.position,
    )
    await repository.save(db, image)
    await image_service.kick(db)
    return image


async def requeue_renditions(db: AsyncSession, product_id: UUID) -> int:
    """Rebuild the resized copies of all of a product's images (404 for an unknown product)."""
    product = await get_by_id(db, product_id)
    return await image_service.requeue_product(db, product.id)


async def create_collection(db: AsyncSession, data: CollectionCreate) -> Collection:
    if await repository.collection_slug_exists(db, data.slug):
        raise SlugConflictError(data.slug)
    collection = Collection(
        slug=data.slug,
        title=data.title,
        rule=data.rule.model_dump(mode="json") if data.rule is not None else None,
    )
    try:
        await repository.save(db, collection)
    except IntegrityError as exc:
        await db.rollback()
        raise SlugConflictError(data.slug) from exc
    return collection


async def list_collections(
    db: AsyncSession, page: int, page_size: int
) -> tuple[list[Collection], int]:
    return await repository.list_collections(db, page_size, (page - 1) * page_size)


async def get_collection(db: AsyncSession, collection_id: UUID) -> Collection:
    collection = await repository.get_collection(db, collection_id)
    if collection is None:
        raise CollectionNotFoundError(collection_id)
    return collection


async def get_collection_by_slug(db: AsyncSession, slug: str) -> Collection:
    collection = await repository.get_collection_by_slug(db, slug)
    if collection is None:
        raise CollectionNotFoundError(slug)
    return collection


async def add_member(
    db: AsyncSession, collection_id: UUID, product_id: UUID, position: int = 0
) -> tuple[CollectionMember, bool]:
    """Add a product to a MANUAL collection. Returns (member, created); idempotent."""
    collection = await get_collection(db, collection_id)
    if collection.smart:
        raise CollectionIsSmartError(collection.id)
    await get_by_id(db, product_id)  # fail fast on unknown products
    existing = await repository.get_member(db, collection.id, product_id)
    if existing is not None:
        return existing, False
    member = CollectionMember(collection_id=collection.id, product_id=product_id, position=position)
    try:
        await repository.save(db, member)
    except IntegrityError:
        await db.rollback()  # lost a race to add the same pair: it exists now
        raced = await repository.get_member(db, collection.id, product_id)
        if raced is None:
            raise
        return raced, False
    return member, True


async def remove_member(db: AsyncSession, collection_id: UUID, product_id: UUID) -> None:
    collection = await get_collection(db, collection_id)
    if collection.smart:
        raise CollectionIsSmartError(collection.id)
    if not await repository.delete_member(db, collection.id, product_id):
        raise MemberNotFoundError(collection.id, product_id)


# Which products a smart collection matches, remembered per (collection, catalog version) so a
# public GET does not page the whole catalog through the rule every time. The version comes
# from the database (see repository.catalog_version), so every instance agrees and a change to
# any product or variant starts a fresh scan. The TTL is only a ceiling for the one case the
# version cannot see: a transaction that began before a newer write but committed after it
# (Postgres stamps updated_at with the transaction start).
_MATCH_TTL_SECONDS = 60.0
_MATCH_CACHE_MAX = 256
_matches: dict[tuple, tuple[float, list[tuple[UUID, ProductStatus]]]] = {}


def clear_match_cache() -> None:
    _matches.clear()


async def _smart_matches(
    db: AsyncSession, collection: Collection
) -> list[tuple[UUID, ProductStatus]]:
    """(id, status) of every product the rule matches, newest first. Status stays in the entry
    so the cache is shared by admins (all statuses) and the public (active only)."""
    key = (collection.id, collection.updated_at, await repository.catalog_version(db))
    now = time.monotonic()
    hit = _matches.get(key)
    if hit is not None and now - hit[0] < _MATCH_TTL_SECONDS:
        return hit[1]
    matches = collection_rules.matcher(collection.rule)
    found: list[Product] = []
    async for chunk in repository.iter_products(db):
        found.extend(p for p in chunk if matches(p))
    found.sort(key=lambda p: (_utc(p.created_at), p.id), reverse=True)
    entry = [(p.id, p.status) for p in found]
    for stale in [k for k in _matches if k[0] == collection.id]:
        del _matches[stale]  # older versions of this collection can never be asked for again
    if len(_matches) >= _MATCH_CACHE_MAX:
        _matches.pop(next(iter(_matches)))
    _matches[key] = (now, entry)
    return entry


async def collection_products(
    db: AsyncSession,
    collection: Collection,
    page: int,
    page_size: int,
    status: ProductStatus | None,
) -> tuple[list[Product], int]:
    """A collection's products, newest-first for smart ones, member order for manual.

    `status` limits to products in that state (the public passes ACTIVE).
    Smart collections are evaluated by paging the catalog through the rule, so membership is
    always current with no stored copy to drift; the matching ids are cached per catalog
    version (see _smart_matches) and only the requested page is loaded.
    """
    if not collection.smart:
        return await repository.list_collection_members(
            db, collection.id, page_size, (page - 1) * page_size, status
        )
    visible = [
        pid for pid, st in await _smart_matches(db, collection) if status is None or st == status
    ]
    start = (page - 1) * page_size
    items = await repository.get_products_by_ids(db, visible[start : start + page_size])
    return items, len(visible)


# --- variants ---------------------------------------------------------------------------


def _is_provider_linked(variant: Variant) -> bool:
    return (variant.attributes or {}).get("provider_variant_id") is not None


async def _product_and_variant(db: AsyncSession, variant_id: UUID) -> tuple[Product, Variant]:
    """Lock the owning product, then find the variant in its freshly loaded set.

    Product first, always: every variant mutation serializes on the product row,
    the same row publish/archive/sync lock, so none of them can interleave.
    """
    found = await repository.get_variant(db, variant_id)
    if found is None:
        raise VariantNotFoundError(variant_id)
    product = await get_by_id(db, found.product_id, for_update=True)
    variant = next((v for v in product.variants if v.id == variant_id), None)
    if variant is None:
        raise VariantNotFoundError(variant_id)  # removed while we waited for the lock
    return product, variant


async def _classify_variant_conflict(
    db: AsyncSession, sku: str, position: int, exc: IntegrityError
) -> Exception:
    """Name the unique key a lost race actually hit (SKU, else the position slot)."""
    await db.rollback()
    if await repository.skus_exist(db, [sku]):
        return SkuConflictError(sku)
    return PositionConflictError(position)


async def add_variant(db: AsyncSession, product_id: UUID, data: VariantAdd) -> Variant:
    product = await get_by_id(db, product_id, for_update=True)
    if product.status == ProductStatus.ARCHIVED:
        raise ProductArchivedError(product.id)
    if await repository.skus_exist(db, [data.sku]):
        raise SkuConflictError(data.sku)
    taken = {v.position for v in product.variants}
    position = data.position if data.position is not None else max(taken, default=-1) + 1
    if position in taken:
        raise PositionConflictError(position)
    attributes = dict(data.attributes)
    if product.status == ProductStatus.ACTIVE:
        # A new variant has no provider mapping yet. On a live product it starts
        # unlisted, or customers could buy it before it can be fulfilled; list it
        # (PATCH attributes {"listed": true}) once it is mapped.
        attributes["listed"] = False
    variant = Variant(
        product_id=product.id,
        sku=data.sku,
        title=data.title,
        price_minor=data.price_minor,
        compare_at_minor=data.compare_at_minor,
        attributes=attributes,
        position=position,
    )
    try:
        await repository.save(db, variant)
    except IntegrityError as exc:  # a concurrent writer took the SKU or the slot
        raise await _classify_variant_conflict(db, data.sku, position, exc) from exc
    return variant


async def update_variant(
    db: AsyncSession, variant_id: UUID, data: VariantUpdate, actor: str
) -> Variant:
    product, variant = await _product_and_variant(db, variant_id)
    if product.status == ProductStatus.ARCHIVED:
        raise ProductArchivedError(product.id)
    sent = data.model_fields_set - {"reason", "confirmed", "allow_below_cost"}
    if not sent:
        return variant
    linked = _is_provider_linked(variant)

    if "title" in sent:
        if linked:
            raise ProviderOwnedFieldError(
                "title", "owned by provider sync and would be overwritten"
            )
        variant.title = data.title

    if sent & {"price_minor", "compare_at_minor"}:
        old_price, old_compare = variant.price_minor, variant.compare_at_minor
        new_price = data.price_minor if "price_minor" in sent else old_price
        new_compare = data.compare_at_minor if "compare_at_minor" in sent else old_compare
        if new_compare is not None and new_compare < new_price:
            raise InvalidVariantError("compare_at_minor must be >= price_minor")
        if "price_minor" in sent and new_price != old_price:
            sync = (product.metafields or {}).get("sync", {}) or {}
            if linked and sync.get("manage_price"):
                raise ProviderOwnedFieldError(
                    "price_minor", "managed by sync (sync.manage_price) and would be overwritten"
                )
            # Money moving on a product customers can buy: explicit intent and a reason.
            if product.status == ProductStatus.ACTIVE and not (data.confirmed and data.reason):
                raise PriceChangeUnconfirmedError()
            cost = rules.cost_minor(variant)
            if cost is not None and new_price <= cost and not data.allow_below_cost:
                raise BelowCostError(variant.sku, new_price, cost)
        if (new_price, new_compare) != (old_price, old_compare):
            db.add(
                VariantPriceChange(
                    variant_id=variant.id,
                    product_id=product.id,
                    sku=variant.sku,
                    old_price_minor=old_price,
                    new_price_minor=new_price,
                    old_compare_at_minor=old_compare,
                    new_compare_at_minor=new_compare,
                    actor=actor,
                    reason=data.reason,
                    # Python clock, not now(): the database's now() is the transaction
                    # start, so edits sharing a transaction would tie in "newest first".
                    created_at=datetime.now(UTC),
                )
            )
            variant.price_minor = new_price
            variant.compare_at_minor = new_compare

    if "attributes" in sent:
        merged = dict(variant.attributes or {})
        for key, value in (data.attributes or {}).items():
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = value
        if _json_size(merged) > MAX_ATTRIBUTES_BYTES:
            raise InvalidVariantError(f"attributes would exceed {MAX_ATTRIBUTES_BYTES} bytes")
        was_listed = rules.is_listed(variant)
        variant.attributes = merged
        if product.status == ProductStatus.ACTIVE and not was_listed and rules.is_listed(variant):
            # Putting a variant on sale: same readiness bar as publishing the product.
            reasons = await _readiness_reasons(db, [variant])
            if reasons:
                variant.attributes = dict(variant.attributes, listed=False)
                raise ProductNotSellableError(reasons)

    if "position" in sent and data.position != variant.position:
        if any(v.position == data.position for v in product.variants if v.id != variant.id):
            raise PositionConflictError(data.position)
        variant.position = data.position

    await repository.save(db, variant)
    return variant


async def delete_variant(db: AsyncSession, variant_id: UUID) -> None:
    product, variant = await _product_and_variant(db, variant_id)
    if product.status != ProductStatus.DRAFT:
        raise VariantNotDeletableError(
            "only variants of draft products can be deleted: orders and history refer to "
            'live ones. Withdraw a live variant with attributes {"listed": false}'
        )
    await repository.delete(db, variant)
    await db.refresh(product, attribute_names=["variants"])  # drop the deleted row from the set


async def reorder_variants(
    db: AsyncSession, product_id: UUID, variant_ids: list[UUID]
) -> list[Variant]:
    product = await get_by_id(db, product_id, for_update=True)
    if product.status == ProductStatus.ARCHIVED:
        raise ProductArchivedError(product.id)
    by_id = {v.id: v for v in product.variants}
    if len(variant_ids) != len(by_id) or set(variant_ids) != set(by_id):
        raise VariantOrderMismatchError()
    # (product_id, position) is unique, so a straight swap would collide mid-way:
    # park everything on distinct negative slots first, then assign the real order.
    for index, variant in enumerate(by_id.values()):
        variant.position = -(index + 1)
    await db.flush()
    for index, variant_id in enumerate(variant_ids):
        by_id[variant_id].position = index
    await db.flush()
    await db.refresh(product, attribute_names=["variants"])
    return list(product.variants)


async def price_history(
    db: AsyncSession, variant_id: UUID, page: int, page_size: int
) -> tuple[list[VariantPriceChange], int]:
    if await repository.get_variant(db, variant_id) is None:
        raise VariantNotFoundError(variant_id)
    return await repository.list_price_changes(db, variant_id, page_size, (page - 1) * page_size)
