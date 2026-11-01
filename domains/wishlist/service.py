"""Wishlist rules: what can be saved, what a saved item looks like today, and the one way a saved
item reaches the cart.

A saved item is a variant. Its state is never stored: it is judged on every read by the same
catalog rule the cart and checkout use, so the wishlist cannot disagree with them about whether
something can be bought. Items that cannot be bought stay visible; that is the point of saving them.
"""

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import wishlist_max_items
from domains.catalog import image_service, rules
from domains.catalog import repository as catalog_repo
from domains.catalog.models import Product, ProductImage, Variant
from domains.orders import service as orders_service
from domains.orders.errors import VariantUnavailableError as CartVariantUnavailableError
from domains.orders.schemas import CartItemAdd
from domains.wishlist import repository, spec_token
from domains.wishlist.errors import (
    ItemUnavailableError,
    SpecChangedError,
    SpecTokenInvalidError,
    VariantNotFoundError,
    WishlistFullError,
    WishlistItemNotFoundError,
)
from domains.wishlist.schemas import (
    CartPreview,
    MergeLine,
    MergeResult,
    MoveResult,
    WishlistProductGroup,
    WishlistVariantView,
)

# Catalog reasons that mean the variant is gone for good or hidden by us, not just out of stock.
_GONE = {"retired", "not_listed", "not_active"}


def availability_of(variant: Variant, product: Product) -> tuple[str, str | None]:
    """(available | unavailable | removed, the catalog's reason). Currency is left out on purpose:
    whether the variant exists and has stock does not depend on how the customer pays."""
    reason = rules.unavailable_reason(variant, product.status, None, currency="USD")
    if reason is None:
        return "available", None
    return ("removed" if reason in _GONE else "unavailable"), reason


def options_of(variant: Variant) -> dict[str, str]:
    """The customer-facing options (Size, Colour): only the `options` the catalog publishes."""
    raw = (variant.attributes or {}).get("options")
    return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}


def image_for(variant: Variant, images: list[ProductImage]) -> ProductImage | None:
    """The variant's own picture when it has one, else the product's first."""
    return next((i for i in images if i.variant_id == variant.id), None) or (
        images[0] if images else None
    )


def _image_url(variant: Variant, images: list[ProductImage]) -> str | None:
    image = image_for(variant, images)
    return None if image is None else image_service.primary_image_url(image.renditions, image.url)


async def _price(db: AsyncSession, variant: Variant, currency: str) -> int | None:
    if currency == "USD":
        return rules.price_for(variant, None)
    rate = await catalog_repo.get_rate(db, currency)
    return None if rate is None else rules.price_for(variant, rate)


async def add_item(db: AsyncSession, customer_id: UUID, variant_id: UUID) -> bool:
    """Save a variant. Returns True when newly saved, False when it was already there. Out of
    stock variants can be saved; ones that are gone or on a product that is not live cannot."""
    found = await repository.variant_with_product(db, variant_id)
    if found is None or availability_of(*found)[0] == "removed":
        raise VariantNotFoundError(variant_id)
    await repository.lock_owner(db, customer_id)
    if await repository.get(db, customer_id, variant_id) is not None:
        return False
    if await repository.count(db, customer_id) >= wishlist_max_items():
        raise WishlistFullError(wishlist_max_items())
    try:
        async with db.begin_nested():
            await repository.add(db, customer_id, variant_id)
    except IntegrityError:
        return False  # a concurrent request saved it first
    return True


async def merge_items(db: AsyncSession, customer_id: UUID, variant_ids: list[UUID]) -> MergeResult:
    """Carry a visitor's saved variants over after sign-in. One bad id never fails the rest."""
    lines: list[MergeLine] = []
    for variant_id in dict.fromkeys(variant_ids):
        try:
            added = await add_item(db, customer_id, variant_id)
            status = "added" if added else "exists"
        except VariantNotFoundError:
            status = "not_found"
        except WishlistFullError:
            status = "full"
        lines.append(MergeLine(variant_id=variant_id, status=status))
    return MergeResult(items=lines)


async def remove_item(db: AsyncSession, customer_id: UUID, variant_id: UUID) -> None:
    item = await repository.get(db, customer_id, variant_id)
    if item is not None:
        await repository.delete(db, item)


async def list_wishlist(
    db: AsyncSession, customer_id: UUID, currency: str, limit: int, offset: int
) -> tuple[list[WishlistProductGroup], int]:
    """One page of saved variants grouped by product, plus the total number of saved variants.
    Unavailable and removed variants are included and say so."""
    total = await repository.count(db, customer_id)
    rows = await repository.list_page(db, customer_id, limit, offset)
    images = await repository.images_for(db, list({p.id for _, _, p in rows}))
    rate = None if currency == "USD" else await catalog_repo.get_rate(db, currency)
    groups: dict[UUID, WishlistProductGroup] = {}
    for item, variant, product in rows:
        product_images = images.get(product.id, [])
        state, reason = availability_of(variant, product)
        group = groups.get(product.id)
        if group is None:
            group = groups[product.id] = WishlistProductGroup(
                product_id=product.id,
                handle=product.handle,
                title=product.title,
                image_url=(
                    image_service.primary_image_url(
                        product_images[0].renditions, product_images[0].url
                    )
                    if product_images
                    else None
                ),
                variants=[],
            )
        group.variants.append(
            WishlistVariantView(
                variant_id=variant.id,
                title=variant.title,
                options=options_of(variant),
                availability=state,
                unavailable_reason=reason,
                price_minor=(rules.price_for(variant, rate) if currency == "USD" or rate else None),
                currency=currency,
                image_url=_image_url(variant, product_images),
                saved_at=item.created_at.isoformat(),
            )
        )
    return list(groups.values()), total


async def cart_preview(
    db: AsyncSession, customer_id: UUID, variant_id: UUID, currency: str
) -> CartPreview:
    """The live spec of a saved variant, and (when it can be bought) the token that proves the
    customer saw it. Another customer's saved item reads as not found."""
    if await repository.get(db, customer_id, variant_id) is None:
        raise WishlistItemNotFoundError(variant_id)
    found = await repository.variant_with_product(db, variant_id)
    if found is None:
        raise WishlistItemNotFoundError(variant_id)
    variant, product = found
    state, reason = availability_of(variant, product)
    options = options_of(variant)
    price = await _price(db, variant, currency)
    images = (await repository.images_for(db, [product.id])).get(product.id, [])
    token = None
    if state == "available" and price is not None:
        digest = spec_token.spec_hash(variant.title, options, price, currency)
        token = spec_token.issue(customer_id, variant_id, digest)
    return CartPreview(
        variant_id=variant.id,
        product_title=product.title,
        title=variant.title,
        options=options,
        price_minor=price,
        currency=currency,
        availability=state,
        unavailable_reason=reason,
        image_url=_image_url(variant, images),
        spec_token=token,
    )


async def move_to_cart(
    db: AsyncSession,
    customer_id: UUID,
    variant_id: UUID,
    token: str,
    quantity: int,
    currency: str,
) -> MoveResult:
    """Put a saved variant in the cart, once.

    The wishlist row is locked first and deleted in the same transaction as the cart write, so
    two taps or two devices cannot add it twice: the second finds no row. The token must be from
    a preview of this exact variant, and what it showed (options and price) must still be true.
    """
    item = await repository.get(db, customer_id, variant_id, for_update=True)
    if item is None:
        raise WishlistItemNotFoundError(variant_id)
    confirmed = spec_token.read(token, customer_id, variant_id)
    if confirmed is None:
        raise SpecTokenInvalidError()
    fresh = await cart_preview(db, customer_id, variant_id, currency)
    if fresh.availability != "available":
        raise ItemUnavailableError(variant_id, fresh.unavailable_reason or "unavailable")
    if spec_token.spec_hash(fresh.title, fresh.options, fresh.price_minor, currency) != confirmed:
        raise SpecChangedError(fresh)
    cart = await orders_service.create_cart(db, customer_id)
    try:
        await orders_service.add_item(
            db,
            customer_id,
            cart.id,
            CartItemAdd(variant_id=variant_id, quantity=quantity),
            currency,
        )
    except CartVariantUnavailableError as exc:
        raise ItemUnavailableError(variant_id, exc.reason) from exc
    await repository.delete(db, item)
    return MoveResult(cart_id=cart.id, variant_id=variant_id, quantity=quantity)
