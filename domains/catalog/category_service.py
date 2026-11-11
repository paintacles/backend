"""Category business logic: the owner's word lists, where each product lands, and the pictures.

No HTTP concepts here, domain exceptions only. Matching itself is `category_matching`; this
module decides when it runs (at sync, when the owner edits words, order or tags, when a category
is deleted) and keeps the one rule that makes it safe: a product the owner placed by hand
(`category_source == "manual"`) is never moved by anything but the owner.
"""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import category_repository as repo
from domains.catalog import image_service, repository
from domains.catalog.category_matching import (
    MAX_WORDS_PER_CATEGORY,
    CategorySource,
    classify,
    matched_words,
    metafield_clues,
    normalize_word,
    product_clues,
    tokenize,
    vetoed_by,
    word_matches,
)
from domains.catalog.errors import (
    CategoryInUseError,
    CategoryNotFoundError,
    CategoryOrderMismatchError,
    CategoryProtectedError,
    InvalidCategoryWordsError,
    ProductNotSellableError,
)
from domains.catalog.models import (
    CATEGORY_IMAGE_SLOTS,
    Category,
    CategoryImage,
    CategoryPageImage,
    Product,
    ProductImage,
    ProductStatus,
)
from domains.catalog.schemas import (
    CategoryCreate,
    CategoryUpdate,
    CollectionImageSet,
)
from shared import handles

FALLBACK_NAME = "Others"
FALLBACK_SLUG = "others"
# Far above any ordinary position, so the fallback always sorts last without being renumbered.
FALLBACK_POSITION = 1_000_000
MAX_PICKER_WORDS = 500


# --- the fallback and the matching context ----------------------------------------------------


async def ensure_fallback(db: AsyncSession) -> Category:
    """The "Others" category, created on first need (a fresh database, a test) so a product
    always has somewhere to land."""
    existing = await repo.get_fallback(db)
    if existing is not None:
        return existing
    fallback = Category(
        slug=FALLBACK_SLUG,
        uid=await repository.free_uid(db, Category),
        name=FALLBACK_NAME,
        words=[],
        position=FALLBACK_POSITION,
        visible=False,
        is_fallback=True,
    )
    try:
        # A savepoint, so losing a race to another request that made it first rolls back only
        # this insert and not the caller's work.
        async with db.begin_nested():
            await repository.save(db, fallback)
    except IntegrityError:
        existing = await repo.get_fallback(db)
        if existing is None:
            raise
        return existing
    return fallback


async def load_for_matching(db: AsyncSession) -> tuple[list[Category], Category]:
    """The categories in the owner's order and the fallback among them."""
    fallback = await ensure_fallback(db)
    return await repo.list_categories(db), fallback


def pick(product: Product, categories: Sequence[Category], fallback: Category) -> Category:
    return classify(product_clues(product), categories) or fallback


async def assign_auto(
    db: AsyncSession,
    product: Product,
    categories: Sequence[Category] | None = None,
    fallback: Category | None = None,
) -> None:
    """Place a product by its words. A product the owner placed by hand stays where it is."""
    if product.category_source == CategorySource.MANUAL.value:
        return
    if categories is None or fallback is None:
        categories, fallback = await load_for_matching(db)
    chosen = pick(product, categories, fallback)
    # Both, so the loaded relationship agrees with the key before the next flush.
    product.category = chosen
    product.category_id = chosen.id
    product.category_source = CategorySource.AUTO.value


async def place_by_owner(db: AsyncSession, product: Product, category_id: UUID | None) -> None:
    """The owner's choice for one product: a category pins it there (manual); null hands it back
    to the word lists."""
    if category_id is None:
        product.category_source = CategorySource.AUTO.value
        await assign_auto(db, product)
        return
    category = await repo.get(db, category_id)
    if category is None:
        raise CategoryNotFoundError(category_id)
    product.category = category
    product.category_id = category.id
    product.category_source = CategorySource.MANUAL.value


# --- words ----------------------------------------------------------------------------------


def normalize_words(raw: Iterable[object], field: str = "words") -> list[str]:
    """The words as stored: normalized, one per entry, no repeats, in the order given. `field`
    (words or exclude_words) is only what a refusal names."""
    seen: dict[str, None] = {}
    for item in raw:
        word = normalize_word(item)
        if word is None:
            shown = str(item)[:40]
            raise InvalidCategoryWordsError(
                f"{shown!r} is not a usable word: send one word of letters and digits per entry",
                field,
            )
        seen.setdefault(word)
    if len(seen) > MAX_WORDS_PER_CATEGORY:
        raise InvalidCategoryWordsError(
            f"at most {MAX_WORDS_PER_CATEGORY} words per category", field
        )
    return list(seen)


def check_no_overlap(words: Sequence[str], exclude_words: Sequence[str]) -> None:
    """A word cannot also be excluded: the exclusion would always win, so the word could never
    match. A plain plural counts as the same word, as it does when matching."""
    for blocked in exclude_words:
        if any(word_matches(word, blocked) for word in words):
            raise InvalidCategoryWordsError(
                f"{blocked!r} is both a word and an excluded word of this category: "
                "an excluded word always wins, so remove it from one of the two lists",
                "exclude_words",
            )


def slug_from(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:180] or "category"


async def reclassify_auto_products(db: AsyncSession, *, dry_run: bool = False) -> dict:
    """Place every automatically placed product again with the current words and order, and
    report what moved. Hand-placed products are not read, let alone moved. With `dry_run`
    nothing is written, so the owner can see the effect first."""
    categories, fallback = await load_for_matching(db)
    moves: dict[UUID, list[UUID]] = {}
    unchanged = to_fallback = from_fallback = 0
    for product_id, metafields, current in await repo.auto_products(db):
        clues = metafield_clues(metafields)
        target = (classify(clues, categories) or fallback).id
        if target == current:
            unchanged += 1
            continue
        moves.setdefault(target, []).append(product_id)
        if target == fallback.id:
            to_fallback += 1
        elif current == fallback.id:
            from_fallback += 1
    moved = sum(len(ids) for ids in moves.values())
    if not dry_run:
        for target, ids in moves.items():
            await repo.assign_products(db, ids, target)
        await db.flush()
    return {
        "dry_run": dry_run,
        "moved": moved,
        "unchanged": unchanged,
        "to_fallback": to_fallback,
        "from_fallback": from_fallback,
    }


async def available_words(db: AsyncSession) -> list[dict]:
    """The words found in the catalog's blueprint titles and tags, most common first, each with
    the category that already holds it: what the owner picks from."""
    categories, _ = await load_for_matching(db)
    counts: Counter[str] = Counter()
    for _pid, metafields, _cid in await repo.all_products(db):
        counts.update(w for w in metafield_clues(metafields) if len(w) > 1 and not w.isdigit())
    ordinary = sorted((c for c in categories if not c.is_fallback), key=lambda c: c.position)
    rows = []
    for word, n in counts.most_common(MAX_PICKER_WORDS):
        holder = next((c for c in ordinary if any(word_matches(word, w) for w in c.words)), None)
        rows.append(
            {
                "word": word,
                "product_count": n,
                "category_id": holder.id if holder else None,
                "category_name": holder.name if holder else None,
            }
        )
    return rows


async def explain(db: AsyncSession, title: str | None, tags: list[str]) -> dict:
    """Where a blueprint title and tags would land, and every category that matched."""
    categories, fallback = await load_for_matching(db)
    clues = tokenize(title)
    for tag in tags:
        clues |= tokenize(tag)
    matches: list[dict] = []
    excluded: list[dict] = []
    for c in sorted(categories, key=lambda c: c.position):
        if c.is_fallback or not (found := matched_words(clues, c.words or [])):
            continue
        if blocked := vetoed_by(clues, c):
            excluded.append({"category": c, "words": found, "excluded_by": blocked})
        else:
            matches.append({"category": c, "words": found})
    chosen = matches[0]["category"] if matches else fallback
    return {
        "category": chosen,
        "is_fallback": not matches,
        "matches": matches,
        "excluded": excluded,
    }


# --- pictures ---------------------------------------------------------------------------------


def _picture_view(slot: str, row: CategoryImage | CategoryPageImage | ProductImage, source: str):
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


def _pick_pictures(own_banner, own_card, product_image) -> tuple[dict | None, dict | None]:
    """(banner, card) to show: a card falls back to a product's picture, a banner to the card,
    so a page is rarely bare. Whatever the fallback, a hidden category keeps its own pictures."""
    if own_card is not None:
        card = _picture_view("card", own_card, "own")
    elif product_image is not None:
        card = _picture_view("card", product_image, "product")
    else:
        card = None
    if own_banner is not None:
        banner = _picture_view("banner", own_banner, "own")
    elif own_card is not None:
        banner = _picture_view("banner", own_card, "card")
    elif product_image is not None:
        banner = _picture_view("banner", product_image, "product")
    else:
        banner = None
    return banner, card


async def _stamp(
    db: AsyncSession, categories: Sequence[Category], *, status: ProductStatus | None
) -> None:
    """Give each category its product count (of products in `status`; every status when None)
    and the pictures to show: three queries however many categories there are."""
    ids = [c.id for c in categories]
    counts = await repo.product_counts(db, status)
    own = await repo.images(db, ids)
    fallback_images = await repo.first_product_images(db, ids)
    for category in categories:
        category.product_count = counts.get(category.id, 0)
        category.banner, category.card = _pick_pictures(
            own.get((category.id, "banner")),
            own.get((category.id, "card")),
            fallback_images.get(category.id),
        )


def _reset_picture(row, data: CollectionImageSet) -> None:
    """A replaced picture starts over: its resized copies are cleared and rebuilt."""
    row.url, row.alt = data.url, data.alt
    row.width_px = row.height_px = None
    row.renditions = []
    row.thumbhash = None
    row.rendition_status = "pending"
    row.rendition_error = None
    row.rendition_attempts = 0


async def set_category_image(
    db: AsyncSession, category_id: UUID, slot: str, data: CollectionImageSet
) -> CategoryImage:
    """Set (or replace) one slot. Works the same while the category is hidden."""
    category = await _locked(db, category_id)
    row = await repo.get_image(db, category.id, slot)
    old_keys = image_service.asset_keys(row) if row else []
    if row is None:
        row = CategoryImage(category_id=category.id, slot=slot, url=data.url, alt=data.alt)
    _reset_picture(row, data)
    await repository.save(db, row)
    if old_keys:
        await image_service.enqueue_cleanup(db, row.id, old_keys)
    await image_service.kick(db)
    return row


async def upload_category_image(
    db: AsyncSession, category_id: UUID, slot: str, data: bytes, alt: str
) -> CategoryImage:
    """Validate untrusted image bytes, store to R2, and set the category slot."""
    alt = alt.strip()
    if not alt or len(alt) > 255:
        raise ValueError("alt text must be between 1 and 255 characters")
    if slot not in CATEGORY_IMAGE_SLOTS:
        raise ValueError(f"unknown slot: {slot}")
    await _locked(db, category_id)
    _, url = await image_service.validate_and_store_source(data)
    return await set_category_image(db, category_id, slot, CollectionImageSet(url=url, alt=alt))


async def remove_category_image(db: AsyncSession, category_id: UUID, slot: str) -> bool:
    """Clear one slot (the fallback applies again). False when there was nothing to clear."""
    category = await _locked(db, category_id)
    row = await repo.get_image(db, category.id, slot)
    if row is None:
        return False
    keys = image_service.asset_keys(row)
    await db.delete(row)
    await db.flush()
    if keys:
        await image_service.enqueue_cleanup(db, row.id, keys)
    return True


async def set_page_image(
    db: AsyncSession, slot: str, data: CollectionImageSet
) -> CategoryPageImage:
    row = await repo.get_page_image(db, slot)
    old_keys = image_service.asset_keys(row) if row else []
    if row is None:
        row = CategoryPageImage(slot=slot, url=data.url, alt=data.alt)
    _reset_picture(row, data)
    await repository.save(db, row)
    if old_keys:
        await image_service.enqueue_cleanup(db, row.id, old_keys)
    await image_service.kick(db)
    return row


async def upload_page_image(
    db: AsyncSession, slot: str, data: bytes, alt: str
) -> CategoryPageImage:
    """Validate untrusted image bytes, store to R2, and set the all-categories page slot."""
    alt = alt.strip()
    if not alt or len(alt) > 255:
        raise ValueError("alt text must be between 1 and 255 characters")
    if slot not in CATEGORY_IMAGE_SLOTS:
        raise ValueError(f"unknown slot: {slot}")
    _, url = await image_service.validate_and_store_source(data)
    return await set_page_image(db, slot, CollectionImageSet(url=url, alt=alt))


async def remove_page_image(db: AsyncSession, slot: str) -> bool:
    row = await repo.get_page_image(db, slot)
    if row is None:
        return False
    keys = image_service.asset_keys(row)
    await db.delete(row)
    await db.flush()
    if keys:
        await image_service.enqueue_cleanup(db, row.id, keys)
    return True


async def get_page(db: AsyncSession) -> dict:
    """The "all categories" page's pictures: a banner falls back to the card, and with neither
    there is nothing to show (the page has no product to borrow a picture from)."""
    own = await repo.page_images(db)
    banner, card = own.get("banner"), own.get("card")
    return {
        "banner": _picture_view("banner", banner, "own")
        if banner is not None
        else _picture_view("banner", card, "card")
        if card is not None
        else None,
        "card": _picture_view("card", card, "own") if card is not None else None,
    }


# --- reading ----------------------------------------------------------------------------------


async def _locked(db: AsyncSession, category_id: UUID) -> Category:
    category = await repo.get(db, category_id, for_update=True)
    if category is None:
        raise CategoryNotFoundError(category_id)
    return category


async def list_categories(db: AsyncSession, *, public: bool = False) -> list[Category]:
    """The owner sees every category with every product counted. Customers see the visible ones
    that hold at least one live product, in the owner's order."""
    categories = await repo.list_categories(db)
    if public:
        categories = [c for c in categories if c.visible and not c.is_fallback]
        await _stamp(db, categories, status=ProductStatus.ACTIVE)
        return [c for c in categories if c.product_count > 0]
    await _stamp(db, categories, status=None)
    return categories


async def get_category(db: AsyncSession, category_id: UUID) -> Category:
    category = await repo.get(db, category_id)
    if category is None:
        raise CategoryNotFoundError(category_id)
    await _stamp(db, [category], status=None)
    return category


async def get_category_by_handle(
    db: AsyncSession, handle: str, *, public: bool = False
) -> Category:
    """Only the uid decides, so a stale slug still lands on the right category. To customers the
    fallback does not exist; a hidden category does (they get the "unavailable" card), counted
    as having no products to list."""
    uid = handles.parse_uid(handle)
    category = await repo.get_by_uid(db, uid) if uid else None
    if category is None or (public and category.is_fallback):
        raise CategoryNotFoundError(handle)
    await _stamp(db, [category], status=ProductStatus.ACTIVE if public else None)
    if public and not category.visible:
        category.product_count = 0
    return category


async def resolve_filter(db: AsyncSession, ref: str) -> Category | None:
    """The category a `type` filter names: a handle (by its uid), else a slug. Slugs that still
    carry the underscores of the old product types (`t_shirts`) work too, so saved shop links
    do not break."""
    ref = ref.strip().lower()
    uid = handles.parse_uid(ref)
    if uid:
        return await repo.get_by_uid(db, uid)
    return await repo.get_by_slug(db, ref.replace("_", "-"))


# --- writing ----------------------------------------------------------------------------------


async def create_category(db: AsyncSession, data: CategoryCreate) -> Category:
    words = normalize_words(data.words)
    exclude_words = normalize_words(data.exclude_words, "exclude_words")
    check_no_overlap(words, exclude_words)
    category = Category(
        slug=data.slug or slug_from(data.name),
        uid=await repository.free_uid(db, Category),
        name=data.name,
        words=words,
        exclude_words=exclude_words,
        position=await repo.next_position(db),
        visible=data.visible,
        size_label=data.size_label,
    )
    await ensure_fallback(db)
    await repository.save(db, category)
    if category.words:
        await reclassify_auto_products(db)
    await _stamp(db, [category], status=None)
    return category


async def update_category(db: AsyncSession, category_id: UUID, data: CategoryUpdate) -> Category:
    category = await _locked(db, category_id)
    sent = data.model_fields_set
    if category.is_fallback:
        if "words" in sent and data.words:
            raise CategoryProtectedError("the fallback category claims no words: it holds the rest")
        if "exclude_words" in sent and data.exclude_words:
            raise CategoryProtectedError("the fallback category claims no words: it holds the rest")
        if "visible" in sent and data.visible:
            raise CategoryProtectedError("the fallback category is never shown to customers")
    if "name" in sent:
        category.name = data.name
    if "slug" in sent:
        category.slug = data.slug
    if "size_label" in sent:
        category.size_label = data.size_label
    if "visible" in sent:
        category.visible = data.visible
    words = list(category.words or [])
    exclude_words = list(category.exclude_words or [])
    if "words" in sent:
        words = normalize_words(data.words)
    if "exclude_words" in sent:
        exclude_words = normalize_words(data.exclude_words, "exclude_words")
    check_no_overlap(words, exclude_words)
    matching_changed = words != list(category.words or []) or exclude_words != list(
        category.exclude_words or []
    )
    category.words = words
    category.exclude_words = exclude_words
    await repository.save(db, category)
    if matching_changed:
        await reclassify_auto_products(db)
    await _stamp(db, [category], status=None)
    return category


async def reorder_categories(db: AsyncSession, ordered: list[UUID]) -> list[Category]:
    """Set the order of the ordinary categories. The fallback is not part of it: it stays last."""
    categories = [c for c in await repo.list_categories(db) if not c.is_fallback]
    known = {c.id for c in categories}
    missing = len(known - set(ordered))
    unexpected = len(set(ordered) - known)
    repeated = len(ordered) - len(set(ordered))
    if missing or unexpected or repeated:
        raise CategoryOrderMismatchError(missing, unexpected, repeated)
    by_id = {c.id: c for c in categories}
    for position, category_id in enumerate(ordered):
        by_id[category_id].position = position
    await db.flush()
    # Where two categories could both claim a product, the first now wins.
    await reclassify_auto_products(db)
    return await list_categories(db)


async def delete_category(
    db: AsyncSession, category_id: UUID, *, confirm: bool = False, move_to: UUID | None = None
) -> tuple[str, int]:
    """Delete a category and its pictures. Returns (slug, products that were in it).

    A category that still holds products is deleted only with `confirm`. Its products then go
    to `move_to` when given (and stay as they were placed there), otherwise they are matched
    again against the remaining categories, hand-placed ones included, since the place the
    owner chose no longer exists; whatever matches nothing lands in "Others".
    """
    category = await _locked(db, category_id)
    if category.is_fallback:
        raise CategoryProtectedError("the fallback category cannot be deleted")
    held = await repo.count_products(db, category.id)
    if held and not confirm:
        raise CategoryInUseError(held)
    target = None
    if move_to is not None:
        if move_to == category.id:
            raise CategoryNotFoundError(move_to)
        target = await repo.get(db, move_to)
        if target is None:
            raise CategoryNotFoundError(move_to)
    if held:
        products = await repo.products_in(db, category.id)
        ids = [p.id for p in products]
        if target is not None:
            await repo.assign_products(db, ids, target.id)
        else:
            await repo.clear_manual_in(db, category.id)
            categories, fallback = await load_for_matching(db)
            remaining = [c for c in categories if c.id != category.id]
            moves: dict[UUID, list[UUID]] = {}
            for product in products:
                chosen = pick(product, remaining, fallback)
                moves.setdefault(chosen.id, []).append(product.id)
            for destination, moved in moves.items():
                await repo.assign_products(db, moved, destination)
    slug = category.slug
    await repo.delete_category(db, category)
    return slug, held


# --- bulk visibility of a category's products -------------------------------------------------


async def publish_drafts(db: AsyncSession, category_id: UUID, *, dry_run: bool = False) -> dict:
    """Take the category's draft products live, one by one through the same publish checks as
    publishing a single product, so nothing unsellable goes live. Products that fail the checks
    are skipped and reported with their reasons; the rest are published.

    This does not touch the category's own visibility, which is only about its page. There is no
    matching "hide all": a live product can only be archived, and archiving is final.
    """
    from domains.catalog import service

    category = await repo.get(db, category_id)
    if category is None:
        raise CategoryNotFoundError(category_id)
    published = 0
    skipped: list[dict] = []
    for product in await repo.products_in(db, category.id, ProductStatus.DRAFT):
        try:
            if dry_run:
                full = await service.get_by_id(db, product.id)
                await service._assert_sellable(db, full)
            else:
                await service.transition(db, product.id, ProductStatus.ACTIVE)
        except ProductNotSellableError as exc:
            skipped.append({"id": product.id, "title": product.title, "reasons": exc.reasons})
            continue
        published += 1
    return {"dry_run": dry_run, "published": published, "skipped": skipped}
