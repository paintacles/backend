"""Store highlights: the (at most 8) products an admin picked for the storefront's spots."""

from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from domains.catalog.models import HIGHLIGHT_LIMIT
from domains.catalog.schemas import ProductResponse, PublicProductResponse


class HighlightsSet(BaseModel):
    """The whole list, first spot first. Replaces whatever was there; an empty list clears it."""

    product_ids: list[UUID] = Field(..., max_length=HIGHLIGHT_LIMIT)

    @field_validator("product_ids")
    @classmethod
    def _no_repeats(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("a product can be highlighted once")
        return value


class HighlightItem(BaseModel):
    position: int  # the spot in the list as shown, 0 first
    curated: bool  # false: filled in from what is trending because a pick was unavailable
    product: ProductResponse | PublicProductResponse


class HighlightsResponse(BaseModel):
    items: list[HighlightItem]
    curated_count: int


class HighlightAdminItem(BaseModel):
    position: int
    product_id: UUID
    handle: str
    title: str
    status: str
    live: bool  # buyable right now; false means the public list skips it
