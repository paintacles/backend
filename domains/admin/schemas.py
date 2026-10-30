"""Admin operations: review queue, compensated actions. Every mutation here
requires an explicit reason AND an explicit confirmation flag, and writes
an audit-trailed order event. There is no quiet admin path by design.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator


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


class RefreshAllReport(BaseModel):
    queued: int  # products with a refresh newly waiting for the task runner
    already_queued: int  # products that already had one waiting; left alone
    not_linked: int  # products with no Printify link; nothing to refresh


class PrintifyDiscoverRequest(ReasonedRequest):
    mirror_images: bool = Field(
        default=False,
        description="Copy Printify mockups to R2 storage for newly imported products.",
    )
    sync_now: bool = Field(
        default=False,
        description="Run imports synchronously instead of queueing for the background runner.",
    )
    refresh_existing: bool = Field(
        default=False,
        description="Queue a content refresh for products already in the local catalog. When False (the default), only missing products are imported, saving compute and network requests.",
    )


class PrintifyDiscoverReport(BaseModel):
    discovered: int  # total products found in the Printify shop
    imported: int = 0  # new products imported immediately (when sync_now=True)
    imported_queued: int = 0  # new products queued for import
    refreshed: int = 0  # existing products refreshed immediately (when sync_now=True)
    refreshed_queued: int = 0  # existing products queued for refresh
    already_queued: int = 0  # products that already had an import or refresh task queued
    skipped_existing: int = 0  # existing products skipped when refresh_existing=False
    failed: list[dict] = Field(default_factory=list)  # failures if sync_now=True


class SyncWarningResponse(BaseModel):
    id: UUID
    kind: str  # for example highlight_removed
    source: str  # which sync raised it: availability_sync or content_sync
    product_id: UUID | None  # None once the product is gone; the title below is a copy
    product_title: str | None
    message: str
    details: dict
    created_at: datetime
    read_at: datetime | None
    read_by: str | None

    model_config = ConfigDict(from_attributes=True)

    @computed_field
    @property
    def unread(self) -> bool:
        """Indicate whether the warning has not yet been marked as read.

        :return: True if read_at is None, False otherwise.
        """
        return self.read_at is None


class UnreadWarningCount(BaseModel):
    unread: int


class MarkWarningsRead(BaseModel):
    """Name the warnings to mark read, or set `all` to mark every unread one."""

    ids: list[UUID] | None = Field(None, min_length=1, max_length=200)
    all: bool = False

    @model_validator(mode="after")
    def _one_of(self) -> MarkWarningsRead:
        """Validate that either a list of IDs or the all flag is supplied, but not both.

        :return: The validated MarkWarningsRead instance.
        """
        if self.all == (self.ids is not None):
            raise ValueError("give either ids or all: true")
        return self


class WarningsMarked(BaseModel):
    marked: int


class CurrencyRateRequest(ReasonedRequest):
    per_usd: Decimal = Field(..., gt=Decimal(0), max_digits=18, decimal_places=8)
    round_step_minor: int = Field(..., ge=1, le=10_000_000)
    allow_large_change: bool = False


class CurrencyRateChangeResponse(BaseModel):
    currency: str
    old_per_usd: Decimal | None
    new_per_usd: Decimal
    actor: str
    reason: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CurrencyRateResponse(BaseModel):
    currency: str
    per_usd: Decimal
    round_step_minor: int
    set_at: datetime
    age_hours: float
    fresh: bool


class CurrencyRatesResponse(BaseModel):
    rates: list[CurrencyRateResponse]
    missing: list[str]
    recent_changes: list[CurrencyRateChangeResponse]


class AdminCustomerSummary(BaseModel):
    id: UUID
    email: str
    first_name: str | None
    last_name: str | None
    phone_masked: str | None
    preferred_currency: str
    created_at: datetime


class AdminCustomerAddress(BaseModel):
    id: UUID
    label: str | None
    first_name: str
    last_name: str
    line1: str
    line2: str | None
    city: str
    province: str | None
    postal_code: str
    country: str
    phone: str | None
    is_default: bool

    model_config = ConfigDict(from_attributes=True)


class AdminCustomerDetail(BaseModel):
    id: UUID
    email: str
    first_name: str | None
    last_name: str | None
    phone: str | None
    preferred_currency: str
    created_at: datetime
    addresses: list[AdminCustomerAddress]
