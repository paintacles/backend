"""Catalog I/O contracts. Request and response shapes are never shared;
read-only fields (ids, timestamps) appear only on responses.
"""

import json
import os
from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from core.pagination import PaginatedResponse
from domains.catalog.artwork_schemas import ProductArtworkResponse
from domains.catalog.category_matching import MAX_WORDS_PER_CATEGORY

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"

# Postgres INT4 ceiling: price/position columns are Integer, so anything larger
# would pass validation here and then fail in the database as a 500.
INT4_MAX = 2_147_483_647

# Sync-owned keys. Printify sync writes these; clients must never forge them,
# because the sweep, the webhook refresh and the publish gate trust them. `owner_tags` is ours
# but has its own validated field (`ProductUpdate.owner_tags`), so the open metafields patch
# cannot write it.
RESERVED_METAFIELD_KEYS = frozenset({"provider", "sync", "images_meta", "version", "owner_tags"})
MAX_OWNER_TAGS = 20
MAX_OWNER_TAG_CHARS = 40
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
    if "channels" in value:
        channels_val = value["channels"]
        if not isinstance(channels_val, dict):
            raise TypeError("metafields.channels must be an object")
        for k, v in channels_val.items():
            if not isinstance(v, bool):
                raise TypeError(f"metafields.channels.{k} must be a boolean")
    return value


class CategoryRef(BaseModel):
    """The category a product belongs to, as a product shows it."""

    id: UUID
    uid: str
    slug: str
    handle: str  # `<slug>-<uid>`, the canonical public path segment
    name: str

    model_config = ConfigDict(from_attributes=True)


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
    # Unlisting any variant of a store highlight is refused (409
    # `product_in_highlights`); true takes the product off the highlights and does it.
    remove_from_highlights: bool = False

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


def check_image_url(value: str) -> str:
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("image url must be https without credentials")
    # Fail closed: with no allowlist configured nothing is accepted.
    if parts.hostname.lower() not in _allowed_image_hosts():
        raise ValueError("image host is not allowed")
    return value.strip()


class ArchiveRequest(BaseModel):
    """Optional body of an archive. A product that is one of the store highlights is refused
    (409 `product_in_highlights`) unless this asks to take it off them as part of archiving."""

    remove_from_highlights: bool = False


class ImageCreate(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)
    alt: str | None = Field(None, max_length=255)
    variant_id: UUID | None = None
    position: int = Field(0, ge=0, le=INT4_MAX)

    @field_validator("url")
    @classmethod
    def _url_allowed(cls, value: str) -> str:
        return check_image_url(value)


class ImageUpdate(BaseModel):
    alt: str | None = Field(None, max_length=255)
    position: int | None = Field(None, ge=0, le=INT4_MAX)
    variant_id: UUID | None = None

    @field_validator("alt")
    @classmethod
    def _alt_clean(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class RenditionResponse(BaseModel):
    width: int
    height: int
    url: str


class ImageResponse(BaseModel):
    """`url` is the original. `renditions` (smallest first, WebP) and `thumbhash` fill in shortly
    after the image is added; use renditions for `srcset` and fall back to `url` while the list
    is empty."""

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
    thumbhash: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ProductCreate(BaseModel):
    slug: str = Field(..., min_length=1, max_length=255, pattern=SLUG_PATTERN)
    title: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(
        None, max_length=MAX_DESCRIPTION_CHARS, description="Plain text; newlines are allowed."
    )
    metafields: dict = Field(default_factory=dict)
    variants: list[VariantCreate] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("metafields")
    @classmethod
    def _metafields_safe(cls, value: dict) -> dict:
        return check_metafields(value) or {}


class ProductUpdate(BaseModel):
    # Words in the URL only; the uid in the handle keeps every old link working.
    slug: str | None = Field(None, min_length=1, max_length=255, pattern=SLUG_PATTERN)
    title: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = Field(
        None, max_length=MAX_DESCRIPTION_CHARS, description="Plain text; newlines are allowed."
    )
    metafields: dict | None = None
    # The owner's correction when the words do not place a product where it belongs. An
    # explicit null hands the product back to the category word lists.
    category_id: UUID | None = None
    # The owner's own tags, kept apart from the supplier's (which every sync rewrites). They
    # only ever match an existing category's words; they never create a category. Replaces the
    # whole list; an empty list clears it.
    owner_tags: list[str] | None = Field(None, max_length=MAX_OWNER_TAGS)

    @field_validator("metafields")
    @classmethod
    def _metafields_safe(cls, value: dict | None) -> dict | None:
        return check_metafields(value)

    @field_validator("owner_tags")
    @classmethod
    def _owner_tags_clean(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        seen: dict[str, str] = {}
        for tag in value:
            tag = tag.strip()
            if not tag or len(tag) > MAX_OWNER_TAG_CHARS:
                raise ValueError(f"each tag is 1 to {MAX_OWNER_TAG_CHARS} characters")
            seen.setdefault(tag.lower(), tag)
        return list(seen.values())


class ProductResponse(BaseModel):
    id: UUID
    slug: str
    uid: str
    handle: str  # `<slug>-<uid>`, the canonical public path segment
    title: str
    description: str | None = Field(
        ..., description="Plain text; section and bullet breaks are `\\n`."
    )
    status: str
    category: CategoryRef | None = None  # the fallback "Others" when nothing else matches
    category_source: str = "auto"  # "manual" once the owner placed the product by hand
    metafields: dict
    variants: list[VariantResponse] = Field(default_factory=list)
    images: list[ImageResponse] = Field(default_factory=list)
    # The print files themselves, not the mockups in `images`. Admin views only.
    has_artwork: bool = False
    artwork: list[ProductArtworkResponse] = Field(default_factory=list)
    artwork_missing_placements: list[str] = Field(default_factory=list)
    # Average of approved reviews (null until one is approved) and how many there are.
    rating_avg: float | None = None
    rating_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PublicOptionValue(BaseModel):
    id: int | None = None  # the supplier's value id; absent on options added by hand
    title: str
    hex: str | None = None  # swatch colour, for colour options


class PublicOption(BaseModel):
    """One option group (Size, Colour): only the values a listed variant still uses."""

    name: str
    type: str = ""
    values: list[PublicOptionValue] = Field(default_factory=list)


class PublicVariant(BaseModel):
    id: UUID
    sku: str
    title: str
    # Null when the currency asked for has no fresh exchange rate (every variant is then
    # unavailable with `unavailable_reason: currency_unavailable`).
    price_minor: int | None
    compare_at_minor: int | None
    options: dict[str, str]  # option name to the value this variant has, e.g. {"Size": "M"}
    position: int
    # The variant the supplier marks as the product's primary one. The storefront opens the
    # product on it and takes the card picture from it. False on every variant of a hand-made
    # product, and on all listed variants when the primary one is no longer listed.
    is_default: bool
    available: bool
    unavailable_reason: str | None


class PublicImage(BaseModel):
    url: str
    alt: str | None
    position: int
    width: int | None
    height: int | None
    renditions: list[RenditionResponse] = Field(default_factory=list)
    thumbhash: str | None = None
    # Variants this picture is for (a colour's mockup lists every size). Empty means it is
    # shared and belongs on every variant.
    variant_ids: list[UUID] = Field(default_factory=list)


class PublicProductResponse(BaseModel):
    """The storefront view of a product: what a shopper (or any signed-out caller) gets. No
    provider ids, cost, sync internals or print files. Prices are in `currency`.

    Built by `printify_sync.present_public`; a test keeps the two in step."""

    id: UUID
    slug: str
    uid: str
    handle: str
    title: str
    description: str | None = Field(
        ..., description="Plain text; section and bullet breaks are `\\n`."
    )
    status: str  # always "active" here
    # Null when the category is hidden from customers or is the fallback.
    category: CategoryRef | None
    rating_avg: float | None
    rating_count: int
    options: list[PublicOption]
    # The supplier's own size chart, passed through as received. Its shape is the supplier's, not
    # ours, so it is an open object; null when the product has none.
    size_guide: dict[str, Any] | None
    currency: str
    available: bool
    price_from_minor: int | None
    variants: list[PublicVariant]
    images: list[PublicImage]


class FacetCount(BaseModel):
    value: str
    count: int


class CategoryFacet(BaseModel):
    handle: str  # what the `type` filter takes
    name: str
    count: int
    size_label: str  # what the size filter is called inside this category


class PriceSpan(BaseModel):
    """The cheapest buyable price of the lowest and highest priced matches, in minor units."""

    min: int | None
    max: int | None


class SearchFacets(BaseModel):
    total: int
    tags: list[FacetCount]
    options: dict[
        str, list[FacetCount]
    ]  # option name to its values with how many products have them
    # Counted without their own filter, so every choice shows what picking it would give.
    categories: list[CategoryFacet] = Field(default_factory=list)  # visible ones only
    colour_families: list[FacetCount] = Field(default_factory=list)  # shared.colour_family names
    price_minor: PriceSpan
    on_sale: int
    available: int


class SearchResponse(PaginatedResponse[ProductResponse | PublicProductResponse]):
    """A page of search results. `fuzzy` says nothing matched exactly and these are the close
    matches (typo tolerance); `suggestion` is the corrected query when one is clear."""

    query: str
    sort: str
    fuzzy: bool = False
    suggestion: str | None = None
    facets: SearchFacets | None = None


class SuggestedProduct(BaseModel):
    title: str
    slug: str
    handle: str
    category: CategoryRef | None = None
    image: PublicImage | None = None  # the first storefront picture
    price_from_minor: int | None = None  # in the response's `currency`; null when not buyable


class SuggestResponse(BaseModel):
    query: str
    currency: str = "USD"  # what `products[].price_from_minor` is in
    # Popular searches that start with the text; with no text, the most searched overall.
    queries: list[str]
    products: list[SuggestedProduct]


class SearchTermCount(BaseModel):
    term: str
    searches: int
    zero_results: int  # the words matched nothing
    near_misses: int  # only close matches (typos or words the catalog does not use)
    unavailable: int  # products matched, none can be bought now


class SearchDayCount(BaseModel):
    day: date
    searches: int
    zero_results: int
    near_misses: int
    unavailable: int


class SearchInsightsResponse(BaseModel):
    days: int
    min_count: int
    searches: int
    zero_result_searches: int
    near_miss_searches: int
    unavailable_searches: int
    distinct_terms: int
    top: list[SearchTermCount]
    zero_results: list[SearchTermCount]
    near_misses: list[SearchTermCount]
    unavailable: list[SearchTermCount]
    # One entry per day of the window, oldest first, days with no searches included.
    daily: list[SearchDayCount]


_TEXT_FIELD_OPS = {
    "title": {"contains", "not_contains", "equals", "starts_with"},
    "tag": {"equals", "not_equals"},
    "option": {"equals"},
}
_INT_FIELD_OPS = {"price_minor": {"gte", "lte"}, "age_days": {"gte", "lte"}}
_BOOL_FIELDS = {"on_sale", "available"}
AGE_DAYS_MAX = 3650


class CollectionCondition(BaseModel):
    """One test a product must pass to belong to a smart collection.

    - title: text match on the product title (contains | not_contains | equals | starts_with)
    - tag: the product carries (equals) or lacks (not_equals) this tag in metafields.tags
    - option: a sellable variant has option `name` set to `value` (equals), e.g. Size = Large
    - price_minor: the product's lowest sellable variant price (gte | lte)
    - age_days: days since the product was created (lte: new arrivals, gte: older than)
    - on_sale: a sellable variant has a compare-at price above its price (is true | false)
    - available: at least one variant can be bought right now (is true | false)
    """

    field: Literal["title", "tag", "option", "price_minor", "age_days", "on_sale", "available"]
    op: Literal[
        "contains", "not_contains", "equals", "not_equals", "starts_with", "gte", "lte", "is"
    ]
    # Strict: lax mode would quietly turn `true` into 1 or 5 into "5" before we look.
    value: StrictStr | StrictInt | StrictBool
    name: str | None = Field(None, min_length=1, max_length=100)  # option only

    model_config = ConfigDict(str_strip_whitespace=True)

    @model_validator(mode="after")
    def _field_op_value_agree(self) -> CollectionCondition:
        if (self.name is not None) != (self.field == "option"):
            raise ValueError("name is required for option conditions and not allowed otherwise")
        if self.field in _TEXT_FIELD_OPS:
            if self.op not in _TEXT_FIELD_OPS[self.field]:
                allowed = ", ".join(sorted(_TEXT_FIELD_OPS[self.field]))
                raise ValueError(f"{self.field} supports {allowed}")
            if not isinstance(self.value, str) or not 1 <= len(self.value) <= 100:
                raise ValueError(f"{self.field} needs a text value of 1 to 100 characters")
        elif self.field in _INT_FIELD_OPS:
            if self.op not in _INT_FIELD_OPS[self.field]:
                raise ValueError(f"{self.field} supports gte, lte")
            if isinstance(self.value, bool) or not isinstance(self.value, int):
                raise ValueError(f"{self.field} needs an integer value")
            ceiling = INT4_MAX if self.field == "price_minor" else AGE_DAYS_MAX
            if not 0 <= self.value <= ceiling:
                raise ValueError(f"{self.field} must be between 0 and {ceiling}")
        else:
            if self.op != "is":
                raise ValueError(f"{self.field} supports is")
            if not isinstance(self.value, bool):
                raise ValueError(f"{self.field} needs true or false")
        return self


class CollectionRule(BaseModel):
    """Membership computed from product data: `all` conditions, or `any` of them."""

    match: Literal["all", "any"] = "all"
    conditions: list[CollectionCondition] = Field(..., min_length=1, max_length=10)


class CollectionCreate(BaseModel):
    slug: str = Field(..., min_length=1, max_length=255, pattern=SLUG_PATTERN)
    title: str = Field(..., min_length=1, max_length=255)
    rule: CollectionRule | None = None  # set: smart; absent: manual (members added by hand)

    model_config = ConfigDict(str_strip_whitespace=True)


class CollectionUpdate(BaseModel):
    """Partial update; only the fields sent change.

    `rule` is tri-state: absent keeps the rule, an object sets or replaces it, and an
    explicit null removes it. A rule change that would add or drop live products is refused
    until it is repeated with `confirm: true` (the refusal reports the numbers).
    `pin_current_matches` goes with removing a rule: it keeps today's matches by pinning them
    as members, so nothing disappears.
    """

    slug: str | None = Field(None, min_length=1, max_length=255, pattern=SLUG_PATTERN)
    title: str | None = Field(None, min_length=1, max_length=255)
    rule: CollectionRule | None = None
    confirm: bool = False
    pin_current_matches: bool = False

    model_config = ConfigDict(str_strip_whitespace=True)

    @model_validator(mode="after")
    def _meaningful(self) -> CollectionUpdate:
        sent = self.model_fields_set
        if not sent & {"slug", "title", "rule"}:
            raise ValueError("nothing to update: send slug, title or rule")
        for key in ("slug", "title"):
            if key in sent and getattr(self, key) is None:
                raise ValueError(f"{key} cannot be null")
        if self.pin_current_matches and not ("rule" in sent and self.rule is None):
            raise ValueError("pin_current_matches only applies when rule is set to null")
        return self


class CollectionImageSet(BaseModel):
    """Sets one slot (banner or card). The alt text is required: it is what a screen reader
    says and what shows when the picture does not load."""

    url: str = Field(..., min_length=1, max_length=2048)
    alt: str = Field(..., min_length=1, max_length=255)

    @field_validator("url")
    @classmethod
    def _url_allowed(cls, value: str) -> str:
        return check_image_url(value)

    @field_validator("alt")
    @classmethod
    def _alt_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("alt text cannot be blank")
        return value


class CollectionImageResponse(BaseModel):
    """`source` says where the picture came from: `own` (set for this slot), `card` (a banner
    that falls back to the card picture) or `product` (the first product's picture, used when
    no card was set). `renditions` and `thumbhash` fill in shortly after an image is set; show
    `url` until then."""

    slot: Literal["banner", "card"]
    url: str
    alt: str | None
    width: int | None
    height: int | None
    renditions: list[RenditionResponse]
    thumbhash: str | None = None
    source: Literal["own", "card", "product"]


class CollectionResponse(BaseModel):
    id: UUID
    slug: str
    uid: str
    handle: str  # `<slug>-<uid>`, the canonical public path segment
    title: str
    # manual: no rule. smart: a rule and no pinned members. hybrid: a rule plus pinned members,
    # which are always shown first and then the products the rule matches (less any excluded).
    kind: Literal["manual", "smart", "hybrid"]
    smart: bool  # has a rule (smart or hybrid)
    rule: dict | None
    member_count: int  # pinned members only; rule matches are not counted
    exclusion_count: int  # products the rule is told never to show
    # Products the collection really shows: pinned members plus rule matches, less exclusions.
    # For the public only active products count; staff see every status.
    product_count: int = 0
    banner: CollectionImageResponse | None = None  # None only when there is nothing to show
    card: CollectionImageResponse | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CollectionMemberAdd(BaseModel):
    product_id: UUID
    position: int | None = Field(None, ge=0, le=10_000)  # absent: after the current last


class CollectionMemberResponse(BaseModel):
    collection_id: UUID
    product_id: UUID
    position: int


class CollectionMemberOrder(BaseModel):
    """The complete new order of a collection's pinned members, first to last."""

    product_ids: list[UUID] = Field(..., min_length=1, max_length=5000)


class CollectionExclusionAdd(BaseModel):
    product_id: UUID


class CollectionExclusionResponse(BaseModel):
    collection_id: UUID
    product_id: UUID
    slug: str
    title: str


# --- categories ---------------------------------------------------------------------------

CATEGORY_NAME_MAX = 80
CATEGORY_SIZE_LABEL_MAX = 32


class CategoryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=CATEGORY_NAME_MAX)
    # Words in the URL only; the uid in the handle keeps every old link working. Taken from the
    # name when absent.
    slug: str | None = Field(None, min_length=1, max_length=255, pattern=SLUG_PATTERN)
    # The words that put a product here (see category_matching). Normalized on the way in.
    words: list[str] = Field(default_factory=list, max_length=MAX_WORDS_PER_CATEGORY)
    # Words that keep a product out even when one of `words` matches. Normalized the same way,
    # and a word cannot be in both lists.
    exclude_words: list[str] = Field(default_factory=list, max_length=MAX_WORDS_PER_CATEGORY)
    size_label: str = Field("Size", min_length=1, max_length=CATEGORY_SIZE_LABEL_MAX)
    visible: bool = True

    model_config = ConfigDict(str_strip_whitespace=True)


class CategoryUpdate(BaseModel):
    """Partial update; only the fields sent change. Changing `words` or `exclude_words` places
    the automatically matched products again; a hand-placed product never moves."""

    name: str | None = Field(None, min_length=1, max_length=CATEGORY_NAME_MAX)
    slug: str | None = Field(None, min_length=1, max_length=255, pattern=SLUG_PATTERN)
    words: list[str] | None = Field(None, max_length=MAX_WORDS_PER_CATEGORY)
    exclude_words: list[str] | None = Field(None, max_length=MAX_WORDS_PER_CATEGORY)
    size_label: str | None = Field(None, min_length=1, max_length=CATEGORY_SIZE_LABEL_MAX)
    visible: bool | None = None

    model_config = ConfigDict(str_strip_whitespace=True)

    @model_validator(mode="after")
    def _meaningful(self) -> CategoryUpdate:
        sent = self.model_fields_set
        if not sent & {"name", "slug", "words", "exclude_words", "size_label", "visible"}:
            raise ValueError(
                "nothing to update: send name, slug, words, exclude_words, size_label or visible"
            )
        for key in sent:
            if getattr(self, key) is None:
                raise ValueError(f"{key} cannot be null")
        return self


class CategoryOrder(BaseModel):
    category_ids: list[UUID] = Field(..., max_length=200)


class CategoryResponse(BaseModel):
    """The owner's view of a category."""

    id: UUID
    uid: str
    slug: str
    handle: str  # `<slug>-<uid>`, the canonical public path segment
    name: str
    words: list[str]
    exclude_words: list[str]  # a product with any of these is never placed here
    position: int
    visible: bool  # false: customers get the "unavailable" card; its products are unaffected
    is_fallback: bool  # "Others": holds what nothing else matches; never shown to customers
    size_label: str
    # Products in it: every status for the owner.
    product_count: int = 0
    banner: CollectionImageResponse | None = None
    card: CollectionImageResponse | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PublicCategoryResponse(BaseModel):
    """What a customer sees of a category. A hidden one comes back with `available: false`,
    its name and pictures, and no products to list."""

    id: UUID
    uid: str
    slug: str
    handle: str
    name: str
    size_label: str
    available: bool
    product_count: int  # live products only
    banner: CollectionImageResponse | None = None
    card: CollectionImageResponse | None = None


class CategoriesPageResponse(BaseModel):
    """The pictures of the "all categories" page itself."""

    banner: CollectionImageResponse | None = None
    card: CollectionImageResponse | None = None


class ReclassifyReport(BaseModel):
    dry_run: bool
    moved: int  # products that changed category
    unchanged: int
    to_fallback: int  # of the moved: now in "Others"
    from_fallback: int  # of the moved: found a home out of "Others"


class AvailableWord(BaseModel):
    word: str
    product_count: int  # products whose clues contain it
    category_id: UUID | None  # the category that already holds it, if any
    category_name: str | None


class CategoryMatch(BaseModel):
    category: CategoryRef
    words: list[str]


class CategoryExclusion(BaseModel):
    """A category that had a word among the clues but was ruled out by an excluded word."""

    category: CategoryRef
    words: list[str]  # its words that matched
    excluded_by: list[str]  # its excluded words that were among the clues


class ExplainResponse(BaseModel):
    """Where a title (and tags) would land, and why. `matches` lists every category that would
    take it (a word among the clues, no excluded word), in order; the first is the one chosen.
    `excluded` lists those a word matched but an excluded word turned away."""

    category: CategoryRef
    is_fallback: bool
    matches: list[CategoryMatch]
    excluded: list[CategoryExclusion] = Field(default_factory=list)


class CategoryPublishRequest(BaseModel):
    dry_run: bool = False


class SkippedProduct(BaseModel):
    id: UUID
    title: str
    reasons: list[str]


class CategoryPublishReport(BaseModel):
    """Drafts of a category taken live through the same checks as publishing one by one."""

    dry_run: bool
    published: int
    skipped: list[SkippedProduct]


class BulkPublishRequest(BaseModel):
    product_ids: list[UUID] = Field(
        default_factory=list,
        description="List of product IDs to publish. If empty or omitted, publishes all draft products.",
    )
    dry_run: bool = Field(
        default=False,
        description="If true, tests readiness and reports outcomes without writing changes.",
    )


class BulkPublishReport(BaseModel):
    """Draft products taken live through the same checks as publishing one by one."""

    dry_run: bool
    published: int
    skipped: list[SkippedProduct]


class BulkChannelUpdateRequest(BaseModel):
    """Request to update a channel's publishing flag across multiple products."""

    product_ids: list[UUID] = Field(
        ...,
        min_length=1,
        max_length=500,
        description="List of product IDs to enable or disable for the given channel.",
    )
    channel: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Channel identifier (e.g. 'pinterest', 'google').",
    )
    enabled: bool = Field(
        ...,
        description="Whether publishing to this channel is enabled for the specified products.",
    )


class BulkChannelUpdateReport(BaseModel):
    """Result report of bulk channel update."""

    channel: str
    enabled: bool
    updated: int
    skipped: list[UUID]
