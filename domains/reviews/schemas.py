"""Review request and response contracts: separate shapes for the public, the customer and the
admin, so a field only appears where it is meant to."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.pagination import PaginatedResponse

MAX_BULK = 20


def _blank_to_none(value: str | None) -> str | None:
    return value or None


class ReviewCreate(BaseModel):
    product_id: UUID
    rating: int = Field(..., ge=1, le=5)
    title: str | None = Field(None, max_length=120)
    body: str = Field(..., min_length=10, max_length=2000)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    _title = field_validator("title")(_blank_to_none)


class ReviewBulkCreate(BaseModel):
    """One call for a whole checkout: each product still gets its own review."""

    order_id: UUID
    reviews: list[ReviewCreate] = Field(..., min_length=1, max_length=MAX_BULK)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _one_per_product(self) -> ReviewBulkCreate:
        ids = [r.product_id for r in self.reviews]
        if len(ids) != len(set(ids)):
            raise ValueError("each product can be reviewed once per request")
        return self


class ReviewEdit(BaseModel):
    """Only the fields sent change. An empty `title` clears it."""

    rating: int | None = Field(None, ge=1, le=5)
    title: str | None = Field(None, max_length=120)
    body: str | None = Field(None, min_length=10, max_length=2000)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="after")
    def _something_changes(self) -> ReviewEdit:
        if not self.model_fields_set & {"rating", "title", "body"}:
            raise ValueError("send at least one of rating, title, body")
        if "body" in self.model_fields_set and self.body is None:
            raise ValueError("body cannot be cleared")
        if "rating" in self.model_fields_set and self.rating is None:
            raise ValueError("rating cannot be cleared")
        return self


# -- public -----------------------------------------------------------------------------------


class PublicReview(BaseModel):
    author_name: str
    rating: int
    title: str | None
    body: str
    submitted_at: datetime
    verified_buyer: bool = True
    store_reply: str | None
    store_reply_at: datetime | None


class PublicReviewList(PaginatedResponse[PublicReview]):
    """`rating_avg` is null until a review is approved. `breakdown` counts approved reviews per
    star ("1" to "5"); the numbers always add up to `rating_count`."""

    rating_avg: float | None
    rating_count: int
    breakdown: dict[str, int]


# -- the customer's own -----------------------------------------------------------------------


class MyReview(BaseModel):
    id: UUID
    product_id: UUID
    product_title: str
    product_handle: str
    rating: int
    title: str | None
    body: str
    status: Literal["pending", "approved", "rejected", "hidden"]
    bulk_checkout: bool
    submitted_at: datetime
    # The one edit: allowed while `can_edit`. `edit_used` says why it stopped, `edit_until` when.
    can_edit: bool
    edit_used: bool
    edit_until: datetime
    store_reply: str | None
    store_reply_at: datetime | None


class ReviewableItem(BaseModel):
    product_id: UUID
    product_handle: str
    product_title: str
    image_url: str | None
    expires_at: datetime
    days_left: int


class ReviewableOrder(BaseModel):
    order_id: UUID
    order_number: str
    bulk_checkout: bool
    items: list[ReviewableItem]


class BulkLine(BaseModel):
    product_id: UUID
    # `created`, or the error code that stopped this one (the others still went through).
    result: str
    review: MyReview | None = None


class BulkResult(BaseModel):
    order_id: UUID
    items: list[BulkLine]


# -- admin ------------------------------------------------------------------------------------


class ReviewEventView(BaseModel):
    kind: str
    from_status: str | None
    to_status: str | None
    actor: str
    note: str | None
    created_at: datetime


class AdminReview(BaseModel):
    id: UUID
    product_id: UUID
    product_title: str
    customer_id: UUID
    order_id: UUID
    order_number: str
    author_name: str
    rating: int
    title: str | None
    body: str
    status: Literal["pending", "approved", "rejected", "hidden"]
    source: Literal["customer", "admin_entered"]
    bulk_checkout: bool
    flag_reasons: list[str]
    submitted_at: datetime
    edit_count: int
    moderated_at: datetime | None
    moderated_by: str | None
    store_reply: str | None
    store_reply_at: datetime | None
    store_reply_by: str | None
    anonymized: bool


class AdminReviewDetail(AdminReview):
    events: list[ReviewEventView]


class ModerateRequest(BaseModel):
    to_status: Literal["approved", "rejected", "hidden", "pending"]
    note: str | None = Field(None, max_length=500)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    _note = field_validator("note")(_blank_to_none)


class ReplyRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AdminEdit(BaseModel):
    rating: int | None = Field(None, ge=1, le=5)
    title: str | None = Field(None, max_length=120)
    body: str | None = Field(None, min_length=10, max_length=2000)
    note: str = Field(..., min_length=3, max_length=500)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="after")
    def _something_changes(self) -> AdminEdit:
        if not self.model_fields_set & {"rating", "title", "body"}:
            raise ValueError("send at least one of rating, title, body")
        return self


class InjectRequest(BaseModel):
    """Record a review the customer sent by email. `customer_consented` must be true: the admin
    confirms the customer agreed to it being published under their name."""

    order_item_id: UUID
    rating: int = Field(..., ge=1, le=5)
    title: str | None = Field(None, max_length=120)
    body: str = Field(..., min_length=10, max_length=2000)
    status: Literal["approved", "pending"] = "approved"
    note: str = Field(..., min_length=3, max_length=500)
    customer_consented: Literal[True]

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    _title = field_validator("title")(_blank_to_none)
