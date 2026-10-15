"""Catalog business logic: identity conflicts, status machine, publish gate, variant order.

No HTTP concepts here — domain exceptions only. The create path holds no
other pending writes, so an IntegrityError rollback is safe: it discards
only this unit. Pre-checks give friendly errors fast; the catch guards the
check-then-insert race.
"""

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import repository, rules
from domains.catalog.errors import (
    IllegalStatusTransitionError,
    ImageVariantMismatchError,
    PositionConflictError,
    ProductNotFoundError,
    ProductNotSellableError,
    SkuConflictError,
    SlugConflictError,
)
from domains.catalog.models import (
    Collection,
    CollectionMember,
    Product,
    ProductImage,
    ProductStatus,
    Variant,
)
from domains.catalog.schemas import (
    CollectionCreate,
    ImageCreate,
    ProductCreate,
    ProductUpdate,
    VariantCreate,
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
    db: AsyncSession, page: int, page_size: int, status: ProductStatus | None = None
) -> tuple[list[Product], int]:
    return await repository.list_products(db, page_size, (page - 1) * page_size, status)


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


async def _assert_sellable(db: AsyncSession, product: Product) -> None:
    """Publish gate: going live must not create orders we cannot fulfill.

    Needs at least one sellable variant (rules.is_sellable), and every sellable
    variant needs a provider mapping that fulfillment can actually send: print
    files present, except for the `test` provider (mirrors fulfillment.route).
    """
    from domains.fulfillment import repository as fulfillment_repo

    reasons: list[str] = []
    sellable = [v for v in product.variants if rules.is_sellable(v)]
    if not sellable:
        reasons.append("no sellable variant (needs a listed, available variant priced above 0)")
    maps = await fulfillment_repo.list_maps(db, [v.id for v in sellable])
    ready = {
        m.variant_id for m in maps if m.provider == "test" or (m.print_files or {}).get("urls")
    }
    unmapped = [v.sku for v in sellable if v.id not in ready]
    if unmapped:
        shown = ", ".join(unmapped[:10])
        more = f" (+{len(unmapped) - 10} more)" if len(unmapped) > 10 else ""
        reasons.append(f"no provider mapping with print files for: {shown}{more}")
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
    return image


async def create_collection(db: AsyncSession, data: CollectionCreate) -> Collection:
    if await repository.collection_slug_exists(db, data.slug):
        raise SlugConflictError(data.slug)
    collection = Collection(slug=data.slug, title=data.title, rule=data.rule)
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


async def add_member(
    db: AsyncSession, collection_id: UUID, product_id: UUID, position: int = 0
) -> CollectionMember:
    collection = await repository.get_collection(db, collection_id)
    if collection is None:
        raise ProductNotFoundError(collection_id)
    await get_by_id(db, product_id)  # fail fast on unknown products
    # Membership is idempotent: re-adding returns the existing row.
    existing = await repository.get_member(db, collection.id, product_id)
    if existing is not None:
        return existing
    member = CollectionMember(collection_id=collection.id, product_id=product_id, position=position)
    await repository.save(db, member)
    return member
