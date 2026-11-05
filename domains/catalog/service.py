"""Catalog business logic: identity conflicts, status machine, publish gate, variant order.

No HTTP concepts here — domain exceptions only. The create path holds no
other pending writes, so an IntegrityError rollback is safe: it discards
only this unit. Pre-checks give friendly errors fast; the catch guards the
check-then-insert race.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, not_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import frontend_base_url
from domains.catalog import (
    category_service,
    collection_rules,
    highlight_repository,
    image_service,
    repository,
    rules,
)
from domains.catalog.errors import (
    BelowCostError,
    CollectionChangeUnconfirmedError,
    CollectionHasNoRuleError,
    CollectionNotFoundError,
    ExclusionNotFoundError,
    IllegalStatusTransitionError,
    ImageVariantMismatchError,
    InvalidVariantError,
    MemberNotFoundError,
    MemberOrderMismatchError,
    PositionConflictError,
    PriceChangeUnconfirmedError,
    ProductArchivedError,
    ProductImageNotFoundError,
    ProductInHighlightsError,
    ProductIsExcludedError,
    ProductIsPinnedError,
    ProductNotFoundError,
    ProductNotSellableError,
    ProviderOwnedFieldError,
    SkuConflictError,
    VariantNotDeletableError,
    VariantNotFoundError,
    VariantOrderMismatchError,
)
from domains.catalog.models import (
    COLLECTION_IMAGE_SLOTS,
    Collection,
    CollectionExclusion,
    CollectionImage,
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
    CollectionImageSet,
    CollectionUpdate,
    ImageCreate,
    ImageUpdate,
    ProductCreate,
    ProductUpdate,
    VariantAdd,
    VariantCreate,
    VariantUpdate,
    _json_size,
)
from domains.ops import service as ops_service
from domains.ops.models import TaskOutbox
from shared import handles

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
    taken = await repository.skus_exist(db, [v.sku for v in data.variants])
    if taken:
        raise SkuConflictError(min(taken))
    product = Product(
        slug=data.slug,
        uid=await repository.free_uid(db, Product),
        title=data.title,
        description=data.description,
        metafields=dict(data.metafields),
        variants=_build_variants(data.variants),
    )
    try:
        await repository.save(db, product)
    except IntegrityError as exc:
        await db.rollback()
        # A race lost on the SKU lands here (a uid clash is a one-in-a-million event that
        # is left to surface as a retryable error).
        taken_now = await repository.skus_exist(db, [v.sku for v in data.variants])
        if taken_now:
            raise SkuConflictError(min(taken_now)) from exc
        raise
    # After the save, so the SKU race handling above keeps its shape; a hand-made product has
    # no blueprint title, so it lands in "Others" unless the owner places it.
    await category_service.assign_auto(db, product)
    await repository.save(db, product)  # again: the flush expires the computed columns
    # Fresh instances carry no loaded relationships; refresh explicitly so
    # response serialization never triggers lazy IO outside async context.
    await db.refresh(product, attribute_names=["variants", "images"])
    return product


async def get_by_id(db: AsyncSession, product_id: UUID, *, for_update: bool = False) -> Product:
    product = await repository.get_product(db, product_id, for_update=for_update)
    if product is None:
        raise ProductNotFoundError(product_id)
    return product


async def get_by_handle(db: AsyncSession, handle: str) -> Product:
    """The product a public path points at. Only the uid decides: a stale or wrong slug in
    front of it still resolves, and the response's `handle` is the canonical form."""
    uid = handles.parse_uid(handle)
    product = await repository.get_product_by_uid(db, uid) if uid else None
    if product is None:
        raise ProductNotFoundError(handle)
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


def product_public_url(product: Product) -> str:
    """The canonical storefront URL for a product, e.g. https://paintacles.com/products/slug-uid."""
    base = frontend_base_url().rstrip("/")
    return f"{base}/products/{product.handle}"


async def enqueue_indexnow_submission(
    db: AsyncSession,
    product: Product,
    *,
    delay_seconds: int = 120,
) -> TaskOutbox | None:
    """Queue a debounced IndexNow URL submission for an active product.

    Only products with status ACTIVE are submitted. Debouncing (via dedupe_key and run_at)
    coalesces rapid successive edits into a single batch submission.
    """
    if product.status != ProductStatus.ACTIVE:
        return None
    url = product_public_url(product)
    run_at = datetime.now(UTC) + timedelta(seconds=delay_seconds)
    return await ops_service.enqueue_once(
        db,
        task_name="catalog.indexnow_submit",
        payload={"product_id": str(product.id), "url": url},
        dedupe_key=f"indexnow:product:{product.id}",
        run_at=run_at,
    )


async def update(db: AsyncSession, product_id: UUID, data: ProductUpdate) -> Product:
    # Row lock: the metafield merge below is read-modify-write and sync writes
    # the same JSON column.
    product = await get_by_id(db, product_id, for_update=True)
    slug_changed = data.slug is not None and data.slug != product.slug
    # The slug is only words; the uid in the handle is what stays put.
    if data.slug is not None:
        product.slug = data.slug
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
    if data.owner_tags is not None:
        # Kept apart from `tags`, which every sync rewrites from the supplier.
        product.metafields = {**(product.metafields or {}), "owner_tags": data.owner_tags}
    if "category_id" in data.model_fields_set:
        await category_service.place_by_owner(db, product, data.category_id)
    elif data.owner_tags is not None:
        # New tags are new clues; a hand-placed product ignores them.
        await category_service.assign_auto(db, product)
    await repository.save(db, product)
    if slug_changed and product.status == ProductStatus.ACTIVE:
        await enqueue_indexnow_submission(db, product)
    return product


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


async def transition(
    db: AsyncSession, product_id: UUID, to: ProductStatus, *, remove_from_highlights: bool = False
) -> Product:
    product, _ = await transition_with_highlights(
        db, product_id, to, remove_from_highlights=remove_from_highlights
    )
    return product


async def transition_with_highlights(
    db: AsyncSession, product_id: UUID, to: ProductStatus, *, remove_from_highlights: bool = False
) -> tuple[Product, int | None]:
    """Move a product along its status machine. Returns (product, the highlight position it
    was taken off, if any).

    Archiving a store highlight is refused (ProductInHighlightsError, with its position) so a
    spot is never left pointing at a product nobody can buy; `remove_from_highlights` takes it
    off in the same transaction instead."""
    # Row lock: without it a concurrent publish and archive both read DRAFT and
    # the last write wins, which could reactivate an archived (terminal) product.
    # It is also what orders an archive against a highlight replacement, which share-locks
    # the product row (see highlight_repository.products_for_share).
    product = await get_by_id(db, product_id, for_update=True)
    if to not in TRANSITIONS[product.status]:
        raise IllegalStatusTransitionError(product.status.value, to.value)
    if to == ProductStatus.ACTIVE:
        await _assert_sellable(db, product)
    removed_from: int | None = None
    if to == ProductStatus.ARCHIVED:
        position = await highlight_repository.position_of(db, product.id)
        if position is not None:
            if not remove_from_highlights:
                raise ProductInHighlightsError(product.id, position)
            removed_from = await highlight_repository.remove(db, product.id)
    product.status = to
    await repository.save(db, product)
    if to == ProductStatus.ACTIVE:
        await enqueue_indexnow_submission(db, product)
    return product, removed_from


async def delete_draft(db: AsyncSession, product_id: UUID) -> None:
    product = await get_by_id(db, product_id, for_update=True)
    if product.status != ProductStatus.DRAFT:
        raise IllegalStatusTransitionError(product.status.value, "deleted")
    # The rows disappear with the product; queue their R2 objects now so the outbox can
    # remove the ones nothing else references after the commit.
    for image in product.images:
        await image_service.enqueue_cleanup(db, image.id, image_service.asset_keys(image))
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


async def upload_product_image(
    db: AsyncSession,
    product_id: UUID,
    data: bytes,
    alt: str | None = None,
    position: int = 0,
    variant_id: UUID | None = None,
) -> ProductImage:
    """Validate untrusted image bytes, store to R2, and add to the product's pictures."""
    product = await get_by_id(db, product_id)
    if variant_id is not None and all(v.id != variant_id for v in product.variants):
        raise ImageVariantMismatchError(variant_id)
    _, url = await image_service.validate_and_store_source(data)
    image = ProductImage(
        product_id=product.id,
        variant_id=variant_id,
        url=url,
        alt=alt,
        position=position,
    )
    await repository.save(db, image)
    await image_service.kick(db)
    return image


async def update_image(
    db: AsyncSession, product_id: UUID, image_id: UUID, data: ImageUpdate
) -> ProductImage:
    """Update a product image's alt text, display position, or linked variant."""
    product = await get_by_id(db, product_id)
    image = next((img for img in product.images if img.id == image_id), None)
    if image is None:
        raise ProductImageNotFoundError(image_id)
    if "variant_id" in data.model_fields_set:
        if data.variant_id is not None and all(v.id != data.variant_id for v in product.variants):
            raise ImageVariantMismatchError(data.variant_id)
        image.variant_id = data.variant_id
    if "alt" in data.model_fields_set:
        image.alt = data.alt
    if "position" in data.model_fields_set and data.position is not None:
        image.position = data.position
    await repository.save(db, image)
    return image


async def requeue_renditions(db: AsyncSession, product_id: UUID) -> int:
    """Rebuild the resized copies of all of a product's images (404 for an unknown product)."""
    product = await get_by_id(db, product_id)
    return await image_service.requeue_product(db, product.id)


def _dialect(db: AsyncSession) -> str:
    return db.get_bind().dialect.name


def _image_view(slot: str, row: CollectionImage | ProductImage, source: str) -> dict:
    return {
        "slot": slot,
        "url": image_service.primary_image_url(row.renditions, row.url),
        "alt": row.alt,
        "width": row.width_px,
        "height": row.height_px,
        "renditions": row.renditions or [],
        "thumbhash": row.thumbhash,
        "source": source,
    }


async def _with_images(db: AsyncSession, *collections: Collection) -> None:
    """Give each collection the banner and card to show. Own pictures come in one query. A
    collection with no card falls back to its first product's picture (one query for it), and
    a banner falls back to the card, so a page always has something once it has any product
    with a picture."""
    own = await repository.collection_images(db, [c.id for c in collections])
    for collection in collections:
        banner, card = own.get((collection.id, "banner")), own.get((collection.id, "card"))
        product = None
        if card is None:
            rule = _rule_clause(collection.id, collection.rule, _dialect(db))
            product = await repository.first_member_image(db, collection.id, rule)
        if card is not None:
            card_view = _image_view("card", card, "own")
        elif product is not None:
            card_view = _image_view("card", product, "product")
        else:
            card_view = None
        if banner is not None:
            banner_view = _image_view("banner", banner, "own")
        elif card is not None:
            banner_view = _image_view("banner", card, "card")
        elif product is not None:
            banner_view = _image_view("banner", product, "product")
        else:
            banner_view = None
        collection.card, collection.banner = card_view, banner_view


async def _product_counts(
    db: AsyncSession, collections: list[Collection], status: ProductStatus | None
) -> dict[UUID, int]:
    """Real product counts, rule matches included: the collection's own membership clause,
    the one every read uses, summed in a single query."""
    dialect, now = _dialect(db), datetime.now(UTC)
    return await repository.product_counts(
        db, {c.id: membership_clause(c, dialect, now) for c in collections}, status
    )


async def _with_counts(
    db: AsyncSession, *collections: Collection, status: ProductStatus | None = None
) -> None:
    """Stamp each collection with its pinned-member count (which also decides its kind), its
    exclusion count, its real product count (of products in `status`; every status when None)
    and the pictures to show."""
    ids = [c.id for c in collections]
    pinned = await repository.member_counts(db, ids)
    excluded = await repository.exclusion_counts(db, ids)
    shown = await _product_counts(db, list(collections), status)
    for collection in collections:
        collection.member_count = pinned.get(collection.id, 0)
        collection.exclusion_count = excluded.get(collection.id, 0)
        collection.product_count = shown.get(collection.id, 0)
    await _with_images(db, *collections)


async def set_collection_image(
    db: AsyncSession, collection_id: UUID, slot: str, data: CollectionImageSet
) -> CollectionImage:
    """Set (or replace) one slot. A replaced picture starts over: its resized copies are
    cleared and rebuilt from the new source."""
    collection = await _locked_collection(db, collection_id, counts=False)
    row = await repository.get_collection_image(db, collection.id, slot)
    old_keys = image_service.asset_keys(row) if row else []
    if row is None:
        row = CollectionImage(collection_id=collection.id, slot=slot, url=data.url, alt=data.alt)
    row.url, row.alt = data.url, data.alt
    row.width_px = row.height_px = None
    row.renditions = []
    row.thumbhash = None
    row.rendition_status = "pending"
    row.rendition_error = None
    row.rendition_attempts = 0
    await repository.save(db, row)
    if old_keys:
        await image_service.enqueue_cleanup(db, row.id, old_keys)
    await image_service.kick(db)
    return row


async def upload_collection_image(
    db: AsyncSession, collection_id: UUID, slot: str, data: bytes, alt: str
) -> CollectionImage:
    """Validate untrusted image bytes, store to R2, and set the slot."""
    alt = alt.strip()
    if not alt or len(alt) > 255:
        raise ValueError("alt text must be between 1 and 255 characters")
    if slot not in COLLECTION_IMAGE_SLOTS:
        raise ValueError(f"unknown slot: {slot}")
    await _locked_collection(db, collection_id, counts=False)
    _, url = await image_service.validate_and_store_source(data)
    return await set_collection_image(db, collection_id, slot, CollectionImageSet(url=url, alt=alt))


async def remove_collection_image(db: AsyncSession, collection_id: UUID, slot: str) -> bool:
    """Clear one slot (the fallback applies again). False when there was nothing to clear."""
    collection = await _locked_collection(db, collection_id, counts=False)
    row = await repository.get_collection_image(db, collection.id, slot)
    if row is None:
        return False
    keys = image_service.asset_keys(row)
    await db.delete(row)
    await db.flush()
    if keys:
        await image_service.enqueue_cleanup(db, row.id, keys)
    return True


def _rule_clause(collection_id: UUID, rule: dict | None, dialect: str, now: datetime | None = None):
    """What a rule shows for this collection: its matches less the excluded products. None
    for a collection with no rule. Every read and every impact count goes through here, so
    "what the shopper sees" has one definition."""
    clause = collection_rules.stored_clause(rule, dialect, now)
    if clause is None:
        return None
    return and_(clause, repository.not_excluded(collection_id))


async def collection_scope(db: AsyncSession, collection_id: UUID):
    """The membership clause for searching within one collection. Raises CollectionNotFoundError."""
    collection = await repository.get_collection(db, collection_id)
    if collection is None:
        raise CollectionNotFoundError(collection_id)
    return membership_clause(collection, _dialect(db))


def membership_clause(collection: Collection, dialect: str, now: datetime | None = None):
    """SQL for "this product is shown in this collection": pinned, or matched by the rule and
    not excluded. The same definition a shopper's read uses, for callers that need the
    collection's products as a group (e.g. recommendations refresh)."""
    pinned = repository._pinned(collection.id)
    matched = _rule_clause(collection.id, collection.rule, dialect, now)
    return pinned if matched is None else or_(pinned, matched)


async def create_collection(db: AsyncSession, data: CollectionCreate) -> Collection:
    collection = Collection(
        slug=data.slug,
        uid=await repository.free_uid(db, Collection),
        title=data.title,
        rule=data.rule.model_dump(mode="json") if data.rule is not None else None,
    )
    await repository.save(db, collection)
    collection.member_count = 0
    collection.exclusion_count = 0
    collection.product_count = 0
    return collection


async def list_collections(
    db: AsyncSession, page: int, page_size: int, *, public: bool = False
) -> tuple[list[Collection], int]:
    """The collections, newest first. Staff see all of them. The public sees only those with at
    least one active product, so the total and the pages count what the public can see. Which
    are empty is decided over all of them in one query before paging (an existence check, not
    a count); only the page's collections are then counted in full."""
    if not public:
        items, total = await repository.list_collections(db, page_size, (page - 1) * page_size)
        await _with_counts(db, *items)
        return items, total
    everything = await repository.all_collections(db)
    dialect, now = _dialect(db), datetime.now(UTC)
    shown = await repository.nonempty_collections(
        db, {c.id: membership_clause(c, dialect, now) for c in everything}, ProductStatus.ACTIVE
    )
    visible = [c for c in everything if c.id in shown]
    start = (page - 1) * page_size
    items = visible[start : start + page_size]
    await _with_counts(db, *items, status=ProductStatus.ACTIVE)
    return items, len(visible)


async def _visible(db: AsyncSession, collection: Collection, public: bool) -> Collection:
    """Stamp the counts; to the public a collection with no active product does not exist."""
    status = ProductStatus.ACTIVE if public else None
    await _with_counts(db, collection, status=status)
    if public and collection.product_count == 0:
        raise CollectionNotFoundError(collection.id)
    return collection


async def get_collection(
    db: AsyncSession, collection_id: UUID, *, public: bool = False
) -> Collection:
    collection = await repository.get_collection(db, collection_id)
    if collection is None:
        raise CollectionNotFoundError(collection_id)
    return await _visible(db, collection, public)


async def get_collection_by_handle(
    db: AsyncSession, handle: str, *, public: bool = False
) -> Collection:
    uid = handles.parse_uid(handle)
    collection = await repository.get_collection_by_uid(db, uid) if uid else None
    if collection is None:
        raise CollectionNotFoundError(handle)
    return await _visible(db, collection, public)


async def require_collection(db: AsyncSession, collection_id: UUID) -> Collection:
    """The collection, without its counts: for callers that only need to know it exists."""
    collection = await repository.get_collection(db, collection_id)
    if collection is None:
        raise CollectionNotFoundError(collection_id)
    return collection


async def _locked_collection(
    db: AsyncSession, collection_id: UUID, *, counts: bool = True
) -> Collection:
    """The collection under a row lock, with its pinned members freshly loaded. Rule, slug and
    member-order changes all start here, so they serialize per collection. `counts=False`
    skips the counts for callers that never read them."""
    collection = await repository.get_collection(db, collection_id, for_update=True)
    if collection is None:
        raise CollectionNotFoundError(collection_id)
    await db.refresh(collection, attribute_names=["members"])
    if counts:
        await _with_counts(db, collection)
    return collection


def _kind(rule: dict | None, pinned: int) -> str:
    if rule is None:
        return "manual"
    return "hybrid" if pinned else "smart"


async def update_collection(
    db: AsyncSession, collection_id: UUID, data: CollectionUpdate
) -> Collection:
    """Change a collection's title, slug and/or rule.

    A rule change that would add or drop live products is refused until `confirm` is set,
    with the numbers in the refusal. Everything is checked before anything is written, so a
    refusal leaves the collection as it was. Removing a rule with `pin_current_matches` turns
    today's matches into pinned members, so no product disappears.
    """
    collection = await _locked_collection(db, collection_id, counts=False)
    sent = data.model_fields_set

    new_rule = data.rule.model_dump(mode="json") if data.rule is not None else None
    pin_ids: list[UUID] = []
    if "rule" in sent and new_rule != collection.rule:
        dialect, now = _dialect(db), datetime.now(UTC)
        pinned = (await repository.member_counts(db, [collection.id])).get(collection.id, 0)
        old = _rule_clause(collection.id, collection.rule, dialect, now)
        new = _rule_clause(collection.id, new_rule, dialect, now)
        added = removed = 0
        if new is not None:
            appears = new if old is None else and_(new, not_(old))
            added = await repository.count_unpinned_matches(
                db, collection.id, appears, ProductStatus.ACTIVE
            )
        if old is not None:
            if data.pin_current_matches:
                pin_ids = await repository.unpinned_match_ids(db, collection.id, old)
            else:
                goes = old if new is None else and_(old, not_(new))
                removed = await repository.count_unpinned_matches(
                    db, collection.id, goes, ProductStatus.ACTIVE
                )
        if (added or removed) and not data.confirm:
            raise CollectionChangeUnconfirmedError(
                _kind(collection.rule, pinned),
                _kind(new_rule, pinned),
                added,
                removed,
            )

    if "slug" in sent:
        collection.slug = data.slug
    if "title" in sent:
        collection.title = data.title
    if "rule" in sent:
        collection.rule = new_rule
    if pin_ids:
        start = await repository.next_member_position(db, collection.id)
        db.add_all(
            CollectionMember(collection_id=collection.id, product_id=pid, position=start + n)
            for n, pid in enumerate(pin_ids)
        )
    await db.flush()
    await db.refresh(collection)
    await _with_counts(db, collection)
    return collection


async def delete_collection(db: AsyncSession, collection_id: UUID) -> str:
    """Delete a collection with its pins and exclusions; returns its slug. The products
    themselves are untouched."""
    collection = await _locked_collection(db, collection_id, counts=False)
    slug = collection.slug
    await repository.delete_collection(db, collection)
    return slug


async def add_member(
    db: AsyncSession, collection_id: UUID, product_id: UUID, position: int | None = None
) -> tuple[CollectionMember, bool]:
    """Pin a product to a collection (any kind: pinning on a rule-driven one makes it hybrid).
    Returns (member, created); idempotent. No position appends after the last member. A
    product the collection excludes cannot be pinned until the exclusion is removed."""
    collection = await repository.get_collection(db, collection_id, for_update=True)
    if collection is None:
        raise CollectionNotFoundError(collection_id)
    await get_by_id(db, product_id)  # fail fast on unknown products
    existing = await repository.get_member(db, collection.id, product_id)
    if existing is not None:
        return existing, False
    if await repository.get_exclusion(db, collection.id, product_id) is not None:
        raise ProductIsExcludedError(collection.id, product_id)
    if position is None:
        position = await repository.next_member_position(db, collection.id)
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
    """Unpin a product. On a rule-driven collection it still shows if the rule matches it;
    exclude it to hide it."""
    collection = await require_collection(db, collection_id)
    if not await repository.delete_member(db, collection.id, product_id):
        raise MemberNotFoundError(collection.id, product_id)


async def exclude_product(
    db: AsyncSession, collection_id: UUID, product_id: UUID
) -> tuple[CollectionExclusion, Product, bool]:
    """Never show this product in a rule-driven collection, whatever the rule matches.
    Returns (exclusion, product, created); idempotent. A pinned product must be unpinned
    first, and a collection with no rule has nothing to exclude from."""
    collection = await repository.get_collection(db, collection_id, for_update=True)
    if collection is None:
        raise CollectionNotFoundError(collection_id)
    if collection.rule is None:
        raise CollectionHasNoRuleError(collection.id)
    product = await get_by_id(db, product_id)
    existing = await repository.get_exclusion(db, collection.id, product_id)
    if existing is not None:
        return existing, product, False
    if await repository.get_member(db, collection.id, product_id) is not None:
        raise ProductIsPinnedError(collection.id, product_id)
    exclusion = CollectionExclusion(collection_id=collection.id, product_id=product_id)
    try:
        await repository.save(db, exclusion)
    except IntegrityError:
        await db.rollback()  # lost a race to exclude the same pair: it exists now
        raced = await repository.get_exclusion(db, collection.id, product_id)
        if raced is None:
            raise
        return raced, product, False
    return exclusion, product, True


async def remove_exclusion(db: AsyncSession, collection_id: UUID, product_id: UUID) -> None:
    """Let a rule show this product again (if it matches)."""
    collection = await require_collection(db, collection_id)
    if not await repository.delete_exclusion(db, collection.id, product_id):
        raise ExclusionNotFoundError(collection.id, product_id)


async def list_exclusions(
    db: AsyncSession, collection_id: UUID, page: int, page_size: int
) -> tuple[list[tuple[CollectionExclusion, Product]], int]:
    collection = await require_collection(db, collection_id)
    return await repository.list_exclusions(db, collection.id, page_size, (page - 1) * page_size)


async def reorder_members(
    db: AsyncSession, collection_id: UUID, product_ids: list[UUID]
) -> list[CollectionMember]:
    """Set the complete order of the pinned members (rule matches are not part of it)."""
    collection = await _locked_collection(db, collection_id, counts=False)
    by_product = {m.product_id: m for m in collection.members}
    if len(product_ids) != len(by_product) or set(product_ids) != set(by_product):
        raise MemberOrderMismatchError()
    for position, product_id in enumerate(product_ids):
        by_product[product_id].position = position
    await db.flush()
    return [by_product[product_id] for product_id in product_ids]


async def collection_products(
    db: AsyncSession,
    collection: Collection,
    page: int,
    page_size: int,
    status: ProductStatus | None,
) -> tuple[list[Product], int]:
    """A collection's products: pinned members first in member order, then (for a rule-driven
    collection) the products its rule matches, newest first, less the excluded ones.

    `status` limits to products in that state (the public passes ACTIVE). The database
    evaluates the rule and pages the result, so the cost of a read does not grow with the
    catalog, and membership is always current because nothing is stored.
    """
    rule = _rule_clause(collection.id, collection.rule, _dialect(db))
    return await repository.list_collection_products(
        db, collection.id, rule, page_size, (page - 1) * page_size, status
    )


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
    variant, _ = await update_variant_with_highlights(db, variant_id, data, actor)
    return variant


async def update_variant_with_highlights(
    db: AsyncSession, variant_id: UUID, data: VariantUpdate, actor: str
) -> tuple[Variant, int | None]:
    """Edit a variant. Returns (variant, the highlight position the product was taken off, if
    any). Unlisting any variant of a store highlight is refused (ProductInHighlightsError)
    unless `remove_from_highlights` asks to take the product off the highlights in the same
    step."""
    product, variant = await _product_and_variant(db, variant_id)
    if product.status == ProductStatus.ARCHIVED:
        raise ProductArchivedError(product.id)
    sent = data.model_fields_set - {
        "reason",
        "confirmed",
        "allow_below_cost",
        "remove_from_highlights",
    }
    if not sent:
        return variant, None
    removed_from: int | None = None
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
        before = variant.attributes
        variant.attributes = merged
        if was_listed and not rules.is_listed(variant):
            # Unlisting any variant is the admin switching part of the product off. For a store
            # highlight that must be deliberate (provider flags are sync-owned, so a change
            # from listed to unlisted here can only be ours).
            # no_autoflush: a refusal must not have written the unlisted state first.
            with db.no_autoflush:
                position = await highlight_repository.position_of(db, product.id)
            if position is not None:
                if not data.remove_from_highlights:
                    variant.attributes = before
                    raise ProductInHighlightsError(product.id, position)
                removed_from = await highlight_repository.remove(db, product.id)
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
    return variant, removed_from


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


async def bulk_publish(
    db: AsyncSession,
    product_ids: list[UUID] | None = None,
    *,
    dry_run: bool = False,
) -> dict:
    """Take draft products live, one by one through the same publish checks as
    publishing a single product. Commits per product on live runs so completed
    products stay published even if a subsequent product fails or hits unsellable.
    Products that fail the checks are skipped and reported with their reasons.
    """
    from sqlalchemy import select

    query = select(Product)
    if product_ids:
        query = query.where(Product.id.in_(product_ids))
    else:
        query = query.where(Product.status == ProductStatus.DRAFT)
    query = query.order_by(Product.created_at, Product.id)

    products = (await db.execute(query)).scalars().all()

    found_ids = {p.id for p in products}
    skipped: list[dict] = []
    if product_ids:
        seen: set[UUID] = set()
        for pid in product_ids:
            if pid not in found_ids and pid not in seen:
                seen.add(pid)
                skipped.append(
                    {
                        "id": pid,
                        "title": "Unknown product",
                        "reasons": ["product not found"],
                    }
                )

    published = 0
    for product in products:
        if product.status != ProductStatus.DRAFT:
            skipped.append(
                {
                    "id": product.id,
                    "title": product.title,
                    "reasons": [
                        f"product is not in draft status (current status: {product.status.value})"
                    ],
                }
            )
            continue

        try:
            if dry_run:
                full = await get_by_id(db, product.id)
                await _assert_sellable(db, full)
            else:
                async with db.begin_nested():
                    await transition(db, product.id, ProductStatus.ACTIVE)
                await db.commit()
            published += 1
        except ProductNotSellableError as exc:
            skipped.append({"id": product.id, "title": product.title, "reasons": exc.reasons})
        except Exception as exc:  # noqa: BLE001
            if not dry_run:
                await db.rollback()
            skipped.append({"id": product.id, "title": product.title, "reasons": [str(exc)]})

    return {"dry_run": dry_run, "published": published, "skipped": skipped}


async def bulk_set_channel(
    db: AsyncSession,
    product_ids: list[UUID],
    channel: str,
    enabled: bool,
) -> dict:
    """Set external channel publishing flag across multiple products in an atomic batch.

    Updates each product's metafields["channels"][channel] without disturbing any other
    metafields. Unknown product IDs are reported in skipped.
    """
    from sqlalchemy import select

    unique_ids = list(dict.fromkeys(product_ids))
    stmt = (
        select(Product)
        .where(Product.id.in_(unique_ids))
        .order_by(Product.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    products = list((await db.execute(stmt)).scalars().all())
    found_ids = {p.id for p in products}
    skipped = [pid for pid in unique_ids if pid not in found_ids]

    updated = 0
    for product in products:
        current_meta = dict(product.metafields or {})
        channels = dict(current_meta.get("channels") or {})
        channels[channel] = enabled
        current_meta["channels"] = channels
        product.metafields = current_meta
        updated += 1

    if updated:
        await db.flush()

    return {
        "channel": channel,
        "enabled": enabled,
        "updated": updated,
        "skipped": skipped,
    }
