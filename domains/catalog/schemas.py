"""Catalog I/O contracts. Request and response shapes are never shared;
read-only fields (ids, timestamps) appear only on responses.
"""

import json
import os
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from domains.catalog.artwork_schemas import ProductArtworkResponse

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"

# Postgres INT4 ceiling: price/position columns are Integer, so anything larger
# would pass validation here and then fail in the database as a 500.
INT4_MAX = 2_147_483_647

# Sync-owned keys. Printify sync writes these; clients must never forge them,
# because the sweep, the webhook refresh and the publish gate trust them.
RESERVED_METAFIELD_KEYS = frozenset({"provider", "sync", "images_meta", "version"})
RESERVED_VARIANT_ATTRS = frozenset(
    {
        "provider",
        "provider_variant_id",
        "provider_enabled",
        "provider_available",
        "provider_price_minor",
        "cost_minor",
        "grams",
        "express_eligible",
        "economy_eligible",
    }
)
MAX_DESCRIPTION_CHARS = 20_000
MAX_METAFIELDS_BYTES = 16_384
MAX_ATTRIBUTES_BYTES = 4_096


def _json_size(value: dict) -> int:
    return len(json.dumps(value, separators=(",", ":"), default=str).encode())


def check_metafields(value: dict | None) -> dict | None:
    if value is None:
        return value
    reserved = sorted(RESERVED_METAFIELD_KEYS & value.keys())
    if reserved:
        raise ValueError(f"reserved metafield keys are sync-owned: {reserved}")
    if _json_size(value) > MAX_METAFIELDS_BYTES:
        raise ValueError(f"metafields exceed {MAX_METAFIELDS_BYTES} bytes")
    return value


def _allowed_image_hosts() -> set[str]:
    """Hosts product images may be served from. Evaluated per call so config
    changes (and tests) take effect without a restart."""
    hosts = {
        h.strip().lower() for h in os.getenv("IMAGE_HOST_ALLOWLIST", "").split(",") if h.strip()
    }
    base_host = urlsplit(os.getenv("R2_PUBLIC_BASE", "")).hostname
    if base_host:
        hosts.add(base_host.lower())
    return hosts


# Where Printify keeps the design files it prints from (a different host from its mockups).
DEFAULT_ARTWORK_HOSTS = ("pfy-prod-image-storage.s3.us-east-2.amazonaws.com",)


def _allowed_artwork_hosts() -> set[str]:
    """Hosts the Printify sync may download design files from: ARTWORK_HOST_ALLOWLIST
    (comma separated) when set, even to nothing, else Printify's own storage bucket."""
    raw = os.getenv("ARTWORK_HOST_ALLOWLIST")
    if raw is None:
        return set(DEFAULT_ARTWORK_HOSTS)
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


class VariantCreate(BaseModel):
    sku: str = Field(..., min_length=1, max_length=128)
    title: str = Field(..., min_length=1, max_length=255)
    price_minor: int = Field(..., ge=1, le=INT4_MAX)
    compare_at_minor: int | None = Field(None, ge=0, le=INT4_MAX)
    attributes: dict = Field(default_factory=dict)
    position: int = Field(0, ge=0, le=10_000)

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("attributes")
    @classmethod
    def _attributes_safe(cls, value: dict) -> dict:
        reserved = sorted(RESERVED_VARIANT_ATTRS & value.keys())
        if reserved:
            raise ValueError(f"reserved variant attributes are sync-owned: {reserved}")
        if _json_size(value) > MAX_ATTRIBUTES_BYTES:
            raise ValueError(f"attributes exceed {MAX_ATTRIBUTES_BYTES} bytes")
        return value

    @model_validator(mode="after")
    def _compare_at_not_below_price(self) -> VariantCreate:
        if self.compare_at_minor is not None and self.compare_at_minor < self.price_minor:
            raise ValueError("compare_at_minor must be >= price_minor")
        return self


class VariantAdd(VariantCreate):
    """Add a variant to an existing product. `position` defaults to the end."""

    position: int | None = Field(None, ge=0, le=10_000)


class VariantUpdate(BaseModel):
    """Edit a variant. Only fields you send change. SKU is identity and immutable.

    - `attributes` is a top-level merge: keys you send are set, a null value deletes
      the key (so `{"listed": false}` withdraws a variant from sale).
    - `compare_at_minor: null` clears the compare-at price.
    - Changing the price of a variant on a LIVE product needs `reason` and
      `confirmed: true`; going to or below production cost also needs
      `allow_below_cost: true`.
    """

    title: str | None = Field(None, min_length=1, max_length=255)
    price_minor: int | None = Field(None, ge=1, le=INT4_MAX)
    compare_at_minor: int | None = Field(None, ge=0, le=INT4_MAX)
    attributes: dict | None = None
    position: int | None = Field(None, ge=0, le=10_000)
    reason: str | None = Field(None, min_length=10, max_length=1000)
    confirmed: bool = False
    allow_below_cost: bool = False

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("attributes")
    @classmethod
    def _attributes_safe(cls, value: dict | None) -> dict | None:
        if value is None:
            return value
        reserved = sorted(RESERVED_VARIANT_ATTRS & value.keys())
        if reserved:
            raise ValueError(f"reserved variant attributes are sync-owned: {reserved}")
        if _json_size(value) > MAX_ATTRIBUTES_BYTES:
            raise ValueError(f"attributes exceed {MAX_ATTRIBUTES_BYTES} bytes")
        return value

    @model_validator(mode="after")
    def _no_null_for_required(self) -> VariantUpdate:
        for name in ("title", "price_minor", "attributes", "position"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class VariantOrder(BaseModel):
    """The complete new order of a product's variants, first to last."""

    variant_ids: list[UUID] = Field(..., min_length=1, max_length=100)


class PriceChangeResponse(BaseModel):
    id: UUID
    variant_id: UUID | None
    product_id: UUID | None
    sku: str
    old_price_minor: int
    new_price_minor: int
    old_compare_at_minor: int | None
    new_compare_at_minor: int | None
    actor: str
    reason: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class VariantResponse(BaseModel):
    id: UUID
    product_id: UUID
    sku: str
    title: str
    price_minor: int
    compare_at_minor: int | None
    attributes: dict
    position: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ImageCreate(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)
    alt: str | None = Field(None, max_length=255)
    variant_id: UUID | None = None
    position: int = Field(0, ge=0, le=INT4_MAX)

    @field_validator("url")
    @classmethod
    def _url_allowed(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("image url must be https without credentials")
        # Fail closed: with no allowlist configured nothing is accepted.
        if parts.hostname.lower() not in _allowed_image_hosts():
            raise ValueError("image host is not allowed")
        return value.strip()


class RenditionResponse(BaseModel):
    width: int
    height: int
    url: str


class ImageResponse(BaseModel):
    """`url` is the original. `renditions` (smallest first, WebP) fill in shortly after the image
    is added; use them for `srcset` and fall back to `url` while the list is empty."""

    id: UUID
    product_id: UUID
    variant_id: UUID | None
    url: str
    alt: str | None
    position: int
    created_at: datetime
    width: int | None = Field(None, validation_alias=AliasChoices("width", "width_px"))
    height: int | None = Field(None, validation_alias=AliasChoices("height", "height_px"))
    renditions: list[RenditionResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class ProductCreate(BaseModel):
    slug: str = Field(..., min_length=1, max_length=255, pattern=SLUG_PATTERN)
    title: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(None, max_length=MAX_DESCRIPTION_CHARS)
    metafields: dict = Field(default_factory=dict)
    variants: list[VariantCreate] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("metafields")
    @classmethod
    def _metafields_safe(cls, value: dict) -> dict:
        return check_metafields(value) or {}


class ProductUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = Field(None, max_length=MAX_DESCRIPTION_CHARS)
    metafields: dict | None = None

    @field_validator("metafields")
    @classmethod
    def _metafields_safe(cls, value: dict | None) -> dict | None:
        return check_metafields(value)


class ProductResponse(BaseModel):
    id: UUID
    slug: str
    title: str
    description: str | None
    status: str
    metafields: dict
    variants: list[VariantResponse] = Field(default_factory=list)
    images: list[ImageResponse] = Field(default_factory=list)
    # The print files themselves, not the mockups in `images`. Admin views only.
    has_artwork: bool = False
    artwork: list[ProductArtworkResponse] = Field(default_factory=list)
    artwork_missing_placements: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


_TEXT_OPS = {"contains", "equals", "starts_with"}


class CollectionCondition(BaseModel):
    """One test a product must pass to belong to a smart collection.

    - title: text match on the product title (contains | equals | starts_with)
    - tag: the product carries this tag in metafields.tags (equals)
    - price_minor: the product's lowest sellable variant price (gte | lte)
    """

    field: Literal["title", "tag", "price_minor"]
    op: Literal["contains", "equals", "starts_with", "gte", "lte"]
    # Strict: lax mode would quietly turn `true` into 1 or 5 into "5" before we look.
    value: StrictStr | StrictInt

    model_config = ConfigDict(str_strip_whitespace=True)

    @model_validator(mode="after")
    def _field_op_value_agree(self) -> CollectionCondition:
        if self.field == "title":
            if self.op not in _TEXT_OPS:
                raise ValueError("title supports contains, equals, starts_with")
            text = True
        elif self.field == "tag":
            if self.op != "equals":
                raise ValueError("tag supports equals")
            text = True
        else:
            if self.op not in ("gte", "lte"):
                raise ValueError("price_minor supports gte, lte")
            text = False
        if text:
            if not isinstance(self.value, str) or not 1 <= len(self.value) <= 100:
                raise ValueError(f"{self.field} needs a text value of 1 to 100 characters")
        elif isinstance(self.value, bool) or not isinstance(self.value, int):
            raise ValueError("price_minor needs an integer value")
        elif not 0 <= self.value <= INT4_MAX:
            raise ValueError(f"price_minor must be between 0 and {INT4_MAX}")
        return self


class CollectionRule(BaseModel):
    """Membership computed from product data: `all` conditions, or `any` of them."""

    match: Literal["all", "any"] = "all"
    conditions: list[CollectionCondition] = Field(..., min_length=1, max_length=10)


class CollectionCreate(BaseModel):
    slug: str = Field(..., min_length=1, max_length=255, pattern=SLUG_PATTERN)
    title: str = Field(..., min_length=1, max_length=255)
    rule: CollectionRule | None = None  # set: smart collection; absent: manual members

    model_config = ConfigDict(str_strip_whitespace=True)


class CollectionResponse(BaseModel):
    id: UUID
    slug: str
    title: str
    smart: bool
    rule: dict | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CollectionMemberAdd(BaseModel):
    product_id: UUID
    position: int = Field(0, ge=0, le=10_000)


class CollectionMemberResponse(BaseModel):
    collection_id: UUID
    product_id: UUID
    position: int

    model_config = ConfigDict(from_attributes=True)
