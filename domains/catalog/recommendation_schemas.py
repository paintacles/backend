"""Request and response shapes for recommendations."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from domains.catalog.schemas import ProductResponse


class RecommendationReason(BaseModel):
    """Why a product is suggested, in terms a person can read: `pinned` (an admin chose it),
    `bought_together` (customers bought it with this, `times` is how often), `similar` (alike
    in title and tags), `trending` (selling and viewed lately), `new` (the newest products)."""

    source: Literal["pinned", "bought_together", "similar", "trending", "new"]
    times: int | None = None


class RecommendationItem(BaseModel):
    reason: RecommendationReason
    product: ProductResponse | dict


class RecommendationsResponse(BaseModel):
    items: list[RecommendationItem]
    # Account picks only: whether they are built from the customer's own purchases (true) or
    # are the general list because there is no history yet (false).
    personalized: bool = False


class OverrideSet(BaseModel):
    related_id: UUID
    action: Literal["pin", "exclude"]


class OverrideResponse(BaseModel):
    product_id: UUID
    related_id: UUID
    slug: str
    title: str
    action: Literal["pin", "exclude"]
    position: int


class RecommendationStatus(BaseModel):
    """Where the refresh is up to, so staleness is something an operator can read."""

    counted_through: datetime | None
    uncounted_orders: int  # settled paid orders waiting to be counted (capped at 1000)
    trending_built_at: datetime | None
    trending_stale: bool
    trending_listed: int
    live_products: int
    live_products_with_similar: int
    oldest_similar: datetime | None
    products_with_sales_or_views: int
    pairs: int
