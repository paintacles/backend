"""Catalog business logic: identity conflicts, status machine, variant order.

No HTTP concepts here — domain exceptions only. The create path holds no
other pending writes, so an IntegrityError rollback is safe: it discards
only this unit. Pre-checks give friendly errors fast; the catch guards the
check-then-insert race.
"""

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import repository
from domains.catalog.errors import (
    IllegalStatusTransitionError,
    ImageVariantMismatchError,
    PositionConflictError,
    ProductNotFoundError,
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
        raise SlugConflictError(data.slug) from exc
    # Fresh instances carry no loaded relationships; refresh explicitly so
    # response serialization never triggers lazy IO outside async context.
    await db.refresh(product, attribute_names=["variants", "images"])
    return product


async def get_by_id(db: AsyncSession, product_id: UUID) -> Product:
    product = await repository.get_product(db, product_id)
    if product is None:
        raise ProductNotFoundError(product_id)
    return product


async def get_by_slug(db: AsyncSession, slug: str) -> Product:
    product = await repository.get_product_by_slug(db, slug)
    if product is None:
        raise ProductNotFoundError(slug)
    return product


async def list_products(db: AsyncSession, page: int, page_size: int) -> tuple[list[Product], int]:
    return await repository.list_products(db, page_size, (page - 1) * page_size)


async def update(db: AsyncSession, product_id: UUID, data: ProductUpdate) -> Product:
    product = await get_by_id(db, product_id)
    # Slug is identity: immutable after creation, never silently rewritten.
    if data.title is not None:
        product.title = data.title
    if data.description is not None:
        product.description = data.description
    if data.metafields is not None:
        product.metafields = dict(data.metafields)
    await repository.save(db, product)
    return product


async def transition(db: AsyncSession, product_id: UUID, to: ProductStatus) -> Product:
    product = await get_by_id(db, product_id)
    if to not in TRANSITIONS[product.status]:
        raise IllegalStatusTransitionError(product.status.value, to.value)
    product.status = to
    await repository.save(db, product)
    return product


async def delete_draft(db: AsyncSession, product_id: UUID) -> None:
    product = await get_by_id(db, product_id)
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
