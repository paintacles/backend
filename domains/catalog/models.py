"""Catalog persistence: products, variants, images, collections.

Shopify refs mirrored: product, variant, image, metafield (as JSONB),
customcollection/smartcollection (manual members + nullable rule).
Principles: UUID PKs, uid/SKU uniqueness at the DB level, enum statuses,
money in minor-unit integers, JSONB for variant attributes.
"""

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.orm.base import NEVER_SET, NO_VALUE

from core.base import Base, IdMixin, TimestampMixin
from shared.handles import UID_LENGTH, make_handle, new_uid


class ProductStatus(str, enum.Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class Product(IdMixin, TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(
            "rating_1_count >= 0 AND rating_2_count >= 0 AND rating_3_count >= 0"
            " AND rating_4_count >= 0 AND rating_5_count >= 0",
            name="rating_counts_not_negative",
        ),
        # "At least N stars" over live products, and the rating sort.
        Index("ix_products_status_rating_avg", "status", "rating_avg"),
        # The storefront's first filter (what kind of thing), always over live products.
        Index("ix_products_status_category_id", "status", "category_id"),
    )

    # Words for people and search engines; free to change and not unique. The uid is the
    # identity (see shared/handles.py): minted once, never edited.
    slug: Mapped[str] = mapped_column(String(255), nullable=False)
    uid: Mapped[str] = mapped_column(
        String(UID_LENGTH), unique=True, nullable=False, default=new_uid
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[ProductStatus] = mapped_column(
        Enum(ProductStatus, name="product_status"),
        nullable=False,
        default=ProductStatus.DRAFT,
    )
    metafields: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    # The category the product belongs to (see `Category`). Sync and the owner's word lists keep
    # it current while `category_source` is "auto"; once the owner picks one by hand it is
    # "manual" and nothing but the owner changes it. A product that matches no category sits in
    # the fallback one ("Others"), so a null here only means "not classified yet".
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    category_source: Mapped[str] = mapped_column(
        String(8), nullable=False, default="auto", server_default="auto"
    )
    # Loaded with the product (a lazy load cannot run in async code). Not a join: a locked read
    # (`FOR UPDATE`) cannot take the nullable side of an outer join in Postgres.
    category: Mapped[Category | None] = relationship(lazy="selectin")

    # Approved-review tallies, one counter per star. Only domains.reviews.repository.bump_rating
    # changes them (and the nightly reconcile repairs drift); `rating_count` and `rating_avg` are
    # computed by the database from them, so the average can never disagree with its counters and
    # can be filtered and sorted on in SQL. Both are null/zero until a review is approved.
    rating_1_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rating_2_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rating_3_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rating_4_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rating_5_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    rating_count: Mapped[int] = mapped_column(
        Integer,
        Computed(
            "rating_1_count + rating_2_count + rating_3_count + rating_4_count + rating_5_count",
            persisted=True,
        ),
    )
    rating_avg: Mapped[float | None] = mapped_column(
        Numeric(3, 2, asdecimal=False),
        Computed(
            "ROUND(1.0 * (rating_1_count + 2 * rating_2_count + 3 * rating_3_count"
            " + 4 * rating_4_count + 5 * rating_5_count)"
            " / NULLIF(rating_1_count + rating_2_count + rating_3_count"
            " + rating_4_count + rating_5_count, 0), 2)",
            persisted=True,
        ),
    )

    @property
    def handle(self) -> str:
        """The public path segment: `<slug>-<uid>`."""
        return make_handle(self.slug, self.uid)

    variants: Mapped[list[Variant]] = relationship(
        back_populates="product", cascade="all, delete-orphan", order_by="Variant.position"
    )
    images: Mapped[list[ProductImage]] = relationship(
        back_populates="product", cascade="all, delete-orphan", order_by="ProductImage.position"
    )
    # Every artwork revision ever uploaded for this product (read-only; written through
    # artwork_service). `artwork` below collapses them to the current file per placement.
    artwork_revisions: Mapped[list["ArtworkAsset"]] = relationship(  # noqa: UP037
        "ArtworkAsset",
        primaryjoin="and_(ArtworkAsset.owner_type == 'product', "
        "foreign(ArtworkAsset.owner_id) == Product.id)",
        viewonly=True,
        order_by="ArtworkAsset.created_at.desc()",
    )

    @property
    def artwork(self) -> list["ArtworkAsset"]:  # noqa: UP037
        """The current file per print position. Empty when revisions were not loaded
        (a freshly created product), never a lazy load."""
        if "artwork_revisions" in sa_inspect(self).unloaded:
            return []
        from domains.catalog.artwork_service import current_by_placement

        return current_by_placement(list(self.artwork_revisions))

    @property
    def artwork_missing_placements(self) -> list[str]:
        """Print positions the provider prints on that have no artwork file yet."""
        expected = (self.metafields or {}).get("artwork_expected", []) or []
        have = {a.placement for a in self.artwork}
        return [p for p in expected if p not in have]

    @property
    def has_artwork(self) -> bool:
        return bool(self.artwork)


class Variant(IdMixin, TimestampMixin, Base):
    __tablename__ = "variants"
    __table_args__ = (
        UniqueConstraint("product_id", "position", name="uq_variants_product_position"),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sku: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    compare_at_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attributes: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    product: Mapped[Product] = relationship(back_populates="variants")


class ProductImage(IdMixin, Base):
    __tablename__ = "product_images"

    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("variants.id", ondelete="SET NULL"), nullable=True
    )
    # The supplier's variant ids this mockup applies to. One mockup serves every size of a
    # colour, which a single `variant_id` cannot say; empty means the image is shared.
    provider_variant_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    url: Mapped[str] = mapped_column(Text, nullable=False)
    # The supplier URL this row was last synced from. `url` may be our R2 mirror, so it
    # cannot say whether the supplier's picture changed; this can.
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The supplier mockup id this row represents (e.g. from Printify). Identity is preserved
    # here so `alt` can store human- and SEO-friendly copy without breaking sync reconciliation.
    # Text, not a short varchar: Printify's id embeds the camera label and can pass 64 characters.
    provider_mockup_id: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    alt: Mapped[str | None] = mapped_column(String(255), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Resized copies made from `url` by a worker (see image_service): [{width, height, url}],
    # smallest first. `rendition_status` is pending, ready or failed; `rendition_error` is a
    # short code, and `rendition_attempts` bounds retries.
    width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    renditions: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    # Base64 ThumbHash of the smallest rendition: a blurred preview to show while the real picture loads.
    thumbhash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rendition_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending", index=True
    )
    rendition_error: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rendition_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    product: Mapped[Product] = relationship(back_populates="images")


class VariantPriceChange(IdMixin, Base):
    """Append-only trail of retail price edits: who, why, from what to what.

    Foreign keys are SET NULL and the SKU is copied, so the trail outlives the
    variant it describes.
    """

    __tablename__ = "variant_price_changes"

    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("variants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sku: Mapped[str] = mapped_column(String(128), nullable=False)
    old_price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    new_price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    old_compare_at_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_compare_at_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Collection(IdMixin, TimestampMixin, Base):
    __tablename__ = "collections"

    # Words for people and search engines; free to change and not unique. The uid is the
    # identity (see shared/handles.py): minted once, never edited.
    slug: Mapped[str] = mapped_column(String(255), nullable=False)
    uid: Mapped[str] = mapped_column(
        String(UID_LENGTH), unique=True, nullable=False, default=new_uid
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    rule: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    @property
    def handle(self) -> str:
        """The public path segment: `<slug>-<uid>`."""
        return make_handle(self.slug, self.uid)

    members: Mapped[list[CollectionMember]] = relationship(
        back_populates="collection",
        cascade="all, delete-orphan",
        order_by="CollectionMember.position",
    )

    # Pinned-member and excluded-product counts, filled in by the service whenever a
    # collection is returned (not columns, and not kept fresh: read them right after the
    # service sets them).
    member_count: int = 0
    exclusion_count: int = 0
    # Every product the collection shows (pinned plus rule matches, less exclusions), for the
    # statuses the reader may see: active only for the public, all for an admin.
    product_count: int = 0
    # The banner and card pictures to show, with fallbacks applied (see service._with_images).
    banner: ClassVar[dict | None] = None
    card: ClassVar[dict | None] = None

    @property
    def smart(self) -> bool:
        """Has a rule: its products are computed (and any pinned members are added to them)."""
        return self.rule is not None

    @property
    def kind(self) -> str:
        """manual: pinned members only. smart: rule only. hybrid: the rule plus pinned members."""
        if self.rule is None:
            return "manual"
        return "hybrid" if self.member_count else "smart"


class CollectionMember(IdMixin, Base):
    __tablename__ = "collection_members"
    __table_args__ = (
        UniqueConstraint("collection_id", "product_id", name="uq_collection_members_pair"),
    )

    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    collection: Mapped[Collection] = relationship(back_populates="members")


class CollectionExclusion(IdMixin, Base):
    """A product a rule-driven collection never shows, whatever its rule matches.

    The mirror image of a pinned member, and the two exclude each other: a product is
    pinned, excluded, or neither. Rows are kept when the rule is removed (they do nothing
    without one) so putting a rule back restores the same collection.
    """

    __tablename__ = "collection_exclusions"
    __table_args__ = (
        UniqueConstraint("collection_id", "product_id", name="uq_collection_exclusions_pair"),
    )

    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )


class Category(IdMixin, TimestampMixin, Base):
    """A kind of product ("Mugs", "Hoodies"): the storefront's browse-by-type grouping.

    Collections are curated by hand; a category is filled automatically. The owner picks the
    `words` that mean this category and every product whose supplier blueprint title or tags
    contain one of them belongs to it (see `category_matching`). Categories are ordered, and
    where a product could be several the first wins. Visibility only decides whether customers
    get the category's page and tile; it never changes whether its products can be bought.

    Exactly one row is the fallback ("Others"): it holds every product no other category claims,
    has no words, always sorts last, can never be deleted and is never shown to customers.
    """

    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint("NOT (is_fallback AND visible)", name="fallback_is_private"),
        # At most one fallback, enforced by the database.
        Index(
            "uq_categories_one_fallback",
            "is_fallback",
            unique=True,
            postgresql_where=text("is_fallback"),
            sqlite_where=text("is_fallback"),
        ),
        Index("ix_categories_position", "position"),
    )

    # Words for people and search engines; free to change and not unique. The uid is the
    # identity (see shared/handles.py): minted once, never edited, so a saved link survives a
    # rename.
    slug: Mapped[str] = mapped_column(String(255), nullable=False)
    uid: Mapped[str] = mapped_column(
        String(UID_LENGTH), unique=True, nullable=False, default=new_uid
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # Normalized lowercase words (one per entry), chosen by the owner.
    words: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    # Words that keep a product OUT even when one of `words` matches: a canvas tote bag has the
    # word "canvas" but is not wall art. Same form as `words`; an excluded word always wins.
    exclude_words: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_fallback: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # What the shop's size filter is called for this category: a mug has a capacity, not a size.
    size_label: Mapped[str] = mapped_column(
        String(32), nullable=False, default="Size", server_default="Size"
    )

    @property
    def handle(self) -> str:
        """The public path segment: `<slug>-<uid>`."""
        return make_handle(self.slug, self.uid)

    # Filled in by the service whenever a category is returned (not columns).
    product_count: int = 0
    banner: ClassVar[dict | None] = None
    card: ClassVar[dict | None] = None


class _PictureColumns:
    """The picture and resized-copy columns shared by every banner/card table. They mean the
    same as on `CollectionImage`: the sweep in `image_service` fills the renditions."""

    slot: Mapped[str] = mapped_column(String(16), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    alt: Mapped[str] = mapped_column(String(255), nullable=False)
    width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    renditions: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    thumbhash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rendition_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending", index=True
    )
    rendition_error: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rendition_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )


class CategoryImage(_PictureColumns, IdMixin, TimestampMixin, Base):
    """A category's own picture for one slot (`banner` or `card`). One row per slot. Kept while
    the category is hidden: only deleting the category removes it."""

    __tablename__ = "category_images"
    __table_args__ = (
        UniqueConstraint("category_id", "slot", name="uq_category_images_slot"),
        CheckConstraint("slot IN ('banner', 'card')", name="slot"),
    )

    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), nullable=False, index=True
    )


class CategoryPageImage(_PictureColumns, IdMixin, TimestampMixin, Base):
    """The banner and card of the "all categories" page itself. The page is one thing, so a
    slot is unique on its own."""

    __tablename__ = "category_page_images"
    __table_args__ = (
        UniqueConstraint("slot", name="uq_category_page_images_slot"),
        CheckConstraint("slot IN ('banner', 'card')", name="slot"),
    )


COLLECTION_IMAGE_SLOTS = ("banner", "card")
CATEGORY_IMAGE_SLOTS = COLLECTION_IMAGE_SLOTS
HIGHLIGHT_LIMIT = 8


class CollectionImage(IdMixin, TimestampMixin, Base):
    """A collection's own picture for one slot: `banner` (top of its page) or `card` (the tile
    on the home and collections pages). One row per slot. Resized by the same sweep as product
    images (see image_service), so the rendition columns mean the same thing here."""

    __tablename__ = "collection_images"
    __table_args__ = (
        UniqueConstraint("collection_id", "slot", name="uq_collection_images_slot"),
        CheckConstraint("slot IN ('banner', 'card')", name="slot"),
    )

    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    slot: Mapped[str] = mapped_column(String(16), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    alt: Mapped[str] = mapped_column(String(255), nullable=False)
    width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    renditions: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    # Base64 ThumbHash of the smallest rendition: a blurred preview to show while the real picture loads.
    thumbhash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rendition_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending", index=True
    )
    rendition_error: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rendition_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )


class StoreHighlight(IdMixin, Base):
    """One of the (at most 8) products an admin picked for the storefront's highlight spots.

    The database itself holds the limit: positions run 0..7 and each is used once, and a
    product appears once."""

    __tablename__ = "store_highlights"
    __table_args__ = (
        CheckConstraint(f"position >= 0 AND position < {HIGHLIGHT_LIMIT}", name="position"),
    )

    position: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, unique=True
    )


class SearchTerm(IdMixin, Base):
    """How many times a term was searched on a day, and how many of those left the shopper
    without what they asked for: nothing matched the words (`zero_results`), only close matches
    (`near_misses`), or matches that cannot be bought now (`unavailable`). A search lands in at
    most one of the three; the rest found something.

    Anonymous by construction: a count per (day, term) with no timestamp finer than the day,
    and nothing about who searched (no account, address, device or session), so a row cannot
    be traced to a person or stitched into one person's history. Terms that look like personal
    data are never stored (see search_query.loggable_term). The daily purge drops old days.
    """

    __tablename__ = "search_terms"
    __table_args__ = (UniqueConstraint("day", "term", name="uq_search_terms_day_term"),)

    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    term: Mapped[str] = mapped_column(String(64), nullable=False)
    searches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    zero_results: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    near_misses: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    unavailable: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class CurrencyRate(IdMixin, TimestampMixin, Base):
    """Admin-set rate that derives a currency's prices from the USD price.

    `per_usd` is units of the currency per 1 USD. Derived prices round UP to a multiple of
    `round_step_minor`. Used by shared/fx.py only; a missing or stale row makes the
    currency unavailable rather than selling at a guessed price.
    """

    __tablename__ = "currency_rates"

    currency: Mapped[str] = mapped_column(String(3), unique=True, nullable=False, index=True)
    per_usd: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    round_step_minor: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str] = mapped_column(String(255), nullable=False)


class CurrencyRateChange(IdMixin, Base):
    """Append-only trail of rate edits: who, why, from what to what."""

    __tablename__ = "currency_rate_changes"

    currency: Mapped[str] = mapped_column(String(3), nullable=False, index=True)
    old_per_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    new_per_usd: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    old_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_step: Mapped[int] = mapped_column(Integer, nullable=False)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# The Product.artwork_revisions relationship names ArtworkAsset: import it so the mapper
# can always resolve it, whichever module a caller imported first.
from domains.catalog.artwork_models import ArtworkAsset


def _freeze_uid(target, value, oldvalue, initiator) -> None:
    """A uid is minted once. Any later change would break every link already shared."""
    if oldvalue not in (None, NO_VALUE, NEVER_SET) and value != oldvalue:
        raise ValueError("uid cannot be changed")


for _model in (Product, Collection):
    event.listen(_model.uid, "set", _freeze_uid)
