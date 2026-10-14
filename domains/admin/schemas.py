"""Admin operations: review queue, compensated actions. Every mutation here
requires an explicit reason AND an explicit confirmation flag, and writes
an audit-trailed order event. There is no quiet admin path by design.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ReasonedRequest(BaseModel):
    reason: str = Field(..., min_length=10, max_length=1000)
    confirmed: bool = Field(..., description="Explicit second intent; must be true")

    model_config = ConfigDict(str_strip_whitespace=True)


class OverrideTotalRequest(ReasonedRequest):
    new_total_minor: int = Field(..., ge=0)


class ForceFulfillRequest(ReasonedRequest):
    pass


class CancelAfterRouteRequest(ReasonedRequest):
    pass


class ReviewItem(BaseModel):
    kind: str
    order_id: UUID | None = None
    product_id: UUID | None = None
    detail: str
    created_at: datetime


class ReviewQueueResponse(BaseModel):
    items: list[ReviewItem]


class PrintifyImportRequest(ReasonedRequest):
    printify_product_id: str = Field(..., min_length=1, max_length=64)
    mirror_images: bool = Field(
        default=False,
        description="Copy Printify mockups to R2 (slow, ~1 fetch/image). Off by default.",
    )


class SyncRequest(ReasonedRequest):
    mirror_images: bool = Field(default=False, description="Copy new mockups to R2 on refresh.")


class SyncReport(BaseModel):
    product_id: str
    slug: str
    report: dict
