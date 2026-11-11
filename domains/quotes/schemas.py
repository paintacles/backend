"""Quotes domain request, response, and view schemas."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from domains.quotes.models import (
    PersonalisationCategory,
    QuoteDeclineReason,
    QuoteStatus,
)
from shared.geo import normalize_country
from shared.validation import field_error

# --- Customer Request Schemas ---


class PersonalisationQuoteCreateRequest(BaseModel):
    variant_id: UUID
    category: PersonalisationCategory
    note: str = Field(..., min_length=3, max_length=300)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


CUSTOM_NOTES_MIN = 20


class BulkQuoteCreateRequest(BaseModel):
    """A bulk request for a catalog product, or for a design that is not in the catalog yet.

    Exactly one of `product_id` and `custom_design` is given. A custom request describes the idea
    in the notes and may name the kind of product (a category handle) it leans towards.
    """

    product_id: UUID | None = None
    custom_design: bool = False
    product_kind: str | None = Field(
        None, min_length=1, max_length=100, pattern=r"^[a-z0-9][a-z0-9-]*$"
    )
    quantity: int = Field(..., ge=20, le=10000)
    target_delivery_date: date | None = None
    destination_country: str = Field(..., min_length=2, max_length=2)
    breakdown_notes: str = Field(..., min_length=5, max_length=1000)

    @field_validator("destination_country", mode="before")
    @classmethod
    def _validate_destination_country(cls, v: object) -> str:
        try:
            return normalize_country(str(v))
        except ValueError, TypeError:
            raise field_error("unsupported_country") from None

    @model_validator(mode="after")
    def _product_or_custom(self) -> BulkQuoteCreateRequest:
        if (self.product_id is None) == (not self.custom_design):
            raise field_error("choose_product_or_custom")
        if self.product_kind is not None and not self.custom_design:
            raise field_error("kind_needs_custom")
        if self.custom_design and len(self.breakdown_notes) < CUSTOM_NOTES_MIN:
            raise field_error("custom_notes_too_short")
        return self

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- Response Schemas ---


class FrozenVariantSnapshot(BaseModel):
    id: UUID | None
    sku: str
    title: str
    product_id: UUID | None
    product_title: str
    price_minor: int
    currency: str
    attributes: dict[str, Any]

    model_config = ConfigDict(from_attributes=True)


class PersonalisationQuoteResponse(BaseModel):
    id: UUID
    status: QuoteStatus
    category: PersonalisationCategory
    note: str
    variant: FrozenVariantSnapshot
    decline_reason: QuoteDeclineReason | None
    customer_message: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FrozenProductSnapshot(BaseModel):
    id: UUID | None
    title: str
    slug: str
    base_price_minor: int
    currency: str

    model_config = ConfigDict(from_attributes=True)


class BulkQuoteResponse(BaseModel):
    id: UUID
    status: QuoteStatus
    product: FrozenProductSnapshot
    quantity: int
    target_delivery_date: date | None
    destination_country: str
    breakdown_notes: str
    custom_design: bool = False
    product_kind: str | None = None
    decline_reason: QuoteDeclineReason | None
    customer_message: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CustomerQuotesListResponse(BaseModel):
    personalisation: list[PersonalisationQuoteResponse]
    bulk: list[BulkQuoteResponse]


# --- Admin Schemas ---


class QuoteAdminUpdateRequest(BaseModel):
    status: QuoteStatus
    admin_notes: str | None = Field(None, max_length=1000)
    decline_reason: QuoteDeclineReason | None = None
    customer_message: str | None = Field(None, max_length=500)
    notify_customer: bool = False

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AdminQuoteListItem(BaseModel):
    id: UUID
    quote_type: Literal["personalisation", "bulk"]
    status: QuoteStatus
    customer_id: UUID
    customer_email: str
    customer_name: str
    details: dict[str, Any]
    admin_notes: str | None
    decline_reason: QuoteDeclineReason | None
    customer_message: str | None
    handled_by: UUID | None
    handled_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminQuotePageResponse(BaseModel):
    items: list[AdminQuoteListItem]
    total: int
    page: int
    page_size: int
    pages: int
