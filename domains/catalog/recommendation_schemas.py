"""Request and response shapes for recommendations."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from core.pagination import PaginatedResponse
from domains.catalog.schemas import CollectionRule, ProductResponse, PublicProductResponse


class RecommendationReason(BaseModel):
    """Why a product is suggested, in terms a person can read: `pinned` (an admin chose it),
    `bought_together` (customers bought it with this, `times` is how often), `similar` (alike
    in title and tags), `trending` (selling and viewed lately), `new` (the newest products)."""

    source: Literal["pinned", "bought_together", "similar", "trending", "new"]
    times: int | None = None


class RecommendationItem(BaseModel):
    reason: RecommendationReason
    product: ProductResponse | PublicProductResponse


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
    held_back_products: int  # kept out of recommendations for a high refund rate
    refund_rate_average: float  # the catalog average that "unusually high" is measured against
    refunds_counted_through: datetime | None


class RefundThresholds(BaseModel):
    """When a product is held back: all three at once."""

    min_units: int  # sold (faded over time), so a handful of sales never flags a product
    min_rate: float  # refunded share of sales
    multiple_of_average: int  # and at least this many times the catalog average


class QualityItem(BaseModel):
    product_id: UUID
    handle: str
    title: str
    status: str
    units: float  # sold, faded with a 90 day half-life
    refunded: float  # refunded unit-equivalents (reason weighted), same fading
    raw_rate: float  # refunded / units
    rate: float  # smoothed toward the catalog average; this is what is judged
    held_back: bool


class QualityList(PaginatedResponse[QualityItem]):
    average_rate: float
    thresholds: RefundThresholds


class QualityBucket(BaseModel):
    key: str
    refunds: int  # approved refund requests
    units: float  # refunded unit-equivalents (not reason weighted)


class VariantQuality(BaseModel):
    variant_id: UUID | None
    title: str
    sold: int
    refunded: float


class ProductQuality(BaseModel):
    """One product's refund picture, with where it comes from, over the last `days` days."""

    product_id: UUID
    handle: str
    title: str
    units: float
    refunded: float
    raw_rate: float
    rate: float
    held_back: bool
    average_rate: float
    thresholds: RefundThresholds
    days: int
    by_reason: list[QualityBucket]
    by_variant: list[VariantQuality]


class PinOrder(BaseModel):
    """Every pinned product exactly once, in the order they should lead."""

    related_ids: list[UUID] = Field(..., max_length=100)


_SCOPE_FIELD = {
    "product": "product_id",
    "products": "product_ids",
    "collection": "collection_id",
    "tag": "tag",
    "rule": "rule",
    "all": None,
}


class RefreshRequest(BaseModel):
    """Refresh recommendations now for a group of products.

    `scope` says which: one `product`, a list of `products`, everything shown in a
    `collection`, everything with a `tag`, everything a collection `rule` matches (any
    condition the collection rules support: title, price, age, options...), or `all`
    (which needs `confirm`). Only live products have similar lists, so only they count.

    A small scope is recomputed during the request. A larger one is put at the front of the
    scheduled refresh's queue, which works through it in bounded batches.

    `count_orders` and `trending` also run those global steps now instead of at the next
    scheduled run. They are not per product: orders are counted once, for everyone."""

    scope: Literal["product", "products", "collection", "tag", "rule", "all"]
    product_id: UUID | None = None
    product_ids: list[UUID] | None = Field(None, min_length=1, max_length=100)
    collection_id: UUID | None = None
    tag: str | None = Field(None, min_length=1, max_length=100)
    rule: CollectionRule | None = None
    confirm: bool = False
    count_orders: bool = False
    trending: bool = False

    @model_validator(mode="after")
    def _the_scope_names_exactly_its_target(self) -> RefreshRequest:
        wanted = _SCOPE_FIELD[self.scope]
        for field in {f for f in _SCOPE_FIELD.values() if f}:
            given = getattr(self, field) is not None
            if field == wanted and not given:
                raise ValueError(f"scope {self.scope} needs {field}")
            if field != wanted and given:
                raise ValueError(f"{field} does not go with scope {self.scope}")
        if self.scope == "all" and not self.confirm:
            raise ValueError("scope all recomputes every product: send confirm: true")
        return self


class RefreshResult(BaseModel):
    scope: str
    matched: int  # live products in the scope
    mode: Literal["none", "inline", "queued", "skipped"]
    recomputed: int = 0  # inline: lists rebuilt during this request
    pushed: int = 0  # inline: neighbour lists that gained one of them
    slow: int = 0  # inline: lists that timed out and were stored empty
    queued: int = 0  # queued: lists put at the front of the scheduled refresh
    orders: dict | None = None  # count_orders: what was counted, or why not
    trending: dict | None = None  # trending: what was rebuilt, or why not
