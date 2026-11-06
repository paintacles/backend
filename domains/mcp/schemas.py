"""Token-budgeted Pydantic schemas for Paintacles MCP tools and protocol responses.

Enforces strict boundary constraints: hard limits on collection sizes,
trimmed text fields, and pruned metadata to prevent LLM context exhaustion.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class McpProductSummary(BaseModel):
    id: UUID
    title: str = Field(..., max_length=120)
    slug: str
    url: str | None = None
    price_minor: int
    currency: str = Field(default="USD", max_length=3)
    thumbnail_url: str | None = None
    in_stock: bool = True
    short_description: str = Field(..., max_length=300)


class McpVariantSummary(BaseModel):
    id: UUID
    title: str = Field(..., max_length=80)
    sku: str
    price_minor: int
    compare_at_minor: int | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class McpProductDetail(BaseModel):
    id: UUID
    title: str = Field(..., max_length=120)
    slug: str
    url: str | None = None
    description: str = Field(..., max_length=300)
    price_minor: int
    currency: str = Field(default="USD", max_length=3)
    thumbnail_url: str | None = None
    variants: list[McpVariantSummary] = Field(default_factory=list, max_length=50)


class McpCategorySummary(BaseModel):
    id: UUID
    name: str = Field(..., max_length=80)
    slug: str


class McpReviewSummary(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    author: str = Field(..., max_length=60)
    comment: str = Field(..., max_length=300)
    created_at: datetime


class McpCartLine(BaseModel):
    line_id: UUID
    variant_id: UUID
    product_title: str = Field(..., max_length=120)
    variant_title: str = Field(..., max_length=80)
    quantity: int = Field(..., ge=1)
    unit_price_minor: int
    line_total_minor: int


class McpCartView(BaseModel):
    cart_id: UUID
    currency: str = Field(default="USD", max_length=3)
    item_count: int
    subtotal_minor: int
    lines: list[McpCartLine] = Field(default_factory=list, max_length=20)


class McpWishlistItem(BaseModel):
    variant_id: UUID
    product_id: UUID
    product_title: str = Field(..., max_length=120)
    variant_title: str = Field(..., max_length=80)
    price_minor: int | None = None
    currency: str = Field(default="USD", max_length=3)
    available: bool = True


class McpWishlistView(BaseModel):
    items: list[McpWishlistItem] = Field(default_factory=list, max_length=30)
    count: int = 0


class McpQuoteResponse(BaseModel):
    cart_id: UUID | None = None
    currency: str = Field(default="USD", max_length=3)
    subtotal_minor: int
    shipping_minor: int
    shipping_label: str | None = None
    tax_minor: int
    discount_minor: int
    total_minor: int
    production_days: int | None = None
    hold_minutes: int | None = None
    lines: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    unavailable: list[dict[str, Any]] = Field(default_factory=list, max_length=10)


class McpAddressSummary(BaseModel):
    id: UUID
    label: str | None = None
    is_default: bool = False
    first_name: str | None = None
    last_name: str | None = None
    line1: str | None = None
    city: str
    province: str | None = None
    country: str = Field(..., max_length=2)
    postal_code: str | None = None


class McpOrderSummary(BaseModel):
    order_id: UUID
    order_number: str
    status: str = "pending_payment"
    total_minor: int
    currency: str = Field(default="USD", max_length=3)
    item_count: int
    is_gift: bool = False
    created: bool = True
    checkout_url: str


class McpPaymentResponse(BaseModel):
    order_id: UUID
    order_number: str
    status: str  # "paid", "requires_action", "pending"
    total_minor: int
    currency: str
    auth_url: str | None = None
    message: str


class McpApprovalLinkResponse(BaseModel):
    order_id: UUID
    order_number: str
    checkout_url: str
    total_minor: int
    currency: str
    status: str


class McpFulfillmentTracking(BaseModel):
    status: str
    carrier: str | None = None
    tracking_number: str | None = None
    tracking_url: str | None = None


class McpOrderTrackingSummary(BaseModel):
    order_id: UUID
    order_number: str
    status: str
    total_minor: int
    currency: str
    created_at: str
    item_count: int
    items: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    is_gift: bool = False
    tracking: McpFulfillmentTracking | None = None


class McpCancelResponse(BaseModel):
    order_id: UUID
    order_number: str
    status: str = "cancelled"
    was_paid: bool = False
    refund_initiated: bool = False
    message: str


class McpResourceDescriptor(BaseModel):
    uri: str
    name: str
    description: str | None = None
    mimeType: str | None = "application/json"


class McpPromptArgument(BaseModel):
    name: str
    description: str | None = None
    required: bool = False


class McpPromptDescriptor(BaseModel):
    name: str
    description: str | None = None
    arguments: list[McpPromptArgument] = Field(default_factory=list)
