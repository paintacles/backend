"""Wishlist request and response contracts."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Availability = Literal["available", "unavailable", "removed"]


class WishlistAdd(BaseModel):
    variant_id: UUID

    model_config = ConfigDict(extra="forbid")


class WishlistMerge(BaseModel):
    """Variants a visitor saved before signing in."""

    variant_ids: list[UUID] = Field(..., min_length=1, max_length=20)

    model_config = ConfigDict(extra="forbid")


class MergeLine(BaseModel):
    variant_id: UUID
    status: Literal["added", "exists", "not_found", "full"]


class MergeResult(BaseModel):
    items: list[MergeLine]


class WishlistVariantView(BaseModel):
    variant_id: UUID
    title: str
    options: dict[str, str]
    availability: Availability
    # Why it cannot be bought now (the catalog's reason), null when available.
    unavailable_reason: str | None
    price_minor: int | None
    currency: str
    image_url: str | None
    saved_at: str


class WishlistProductGroup(BaseModel):
    product_id: UUID
    handle: str
    title: str
    image_url: str | None
    variants: list[WishlistVariantView]


class CartPreview(BaseModel):
    """What the customer must confirm before the item goes to the cart."""

    variant_id: UUID
    product_title: str
    title: str
    options: dict[str, str]
    price_minor: int | None
    currency: str
    availability: Availability
    unavailable_reason: str | None
    image_url: str | None
    # Present only when the item can be bought. Send it back to move the item.
    spec_token: str | None


class MoveToCart(BaseModel):
    spec_token: str = Field(..., min_length=10, max_length=2048)
    quantity: int = Field(1, ge=1, le=10)

    model_config = ConfigDict(extra="forbid")


class MoveResult(BaseModel):
    cart_id: UUID
    variant_id: UUID
    quantity: int
