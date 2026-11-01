"""Pinterest catalog RSS 2.0 XML shopping feed service.

Generates Pinterest-compliant product feeds matching the Google Merchant Center RSS 2.0
standard. Active products with channel enabled (or defaulted) are mapped with their
variants, mockups, taxonomy, and collections.
"""

import os
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.config import frontend_base_url
from domains.catalog import image_service, rules
from domains.catalog import repository as catalog_repo
from domains.catalog.collection_rules import matcher
from domains.catalog.models import Collection, CollectionExclusion, Product

PINTEREST_NS = "http://base.google.com/ns/1.0"


def resolve_product_taxonomy(
    product: Product, collections: list[Collection]
) -> dict[str, str | None]:
    """Map product category hierarchy and active collection memberships to feed tags."""
    cat_name = product.category.name if product.category else None
    cat_slug = product.category.slug if product.category else None

    primary_collection = collections[0] if collections else None
    coll_title = primary_collection.title if primary_collection else None
    coll_slug = primary_collection.slug if primary_collection else None

    # Construct breadcrumb path for <g:product_type>
    if cat_name and coll_title:
        product_type = f"{cat_name} > {coll_title}"
    elif cat_name:
        product_type = cat_name
    elif coll_title:
        product_type = coll_title
    else:
        product_type = None

    # Extract first tag for custom_label_2 if available
    tags = (product.metafields or {}).get("tags", [])
    first_tag = str(tags[0]).strip() if isinstance(tags, list) and tags else None

    return {
        "google_product_category": cat_name,
        "product_type": product_type,
        "custom_label_0": coll_slug,
        "custom_label_1": cat_slug,
        "custom_label_2": first_tag,
    }


async def _load_collections_index(
    db: AsyncSession,
) -> tuple[
    dict[UUID, Collection],
    dict[UUID, set[UUID]],
    list[tuple[Collection, Callable[[Product], bool]]],
    dict[UUID, set[UUID]],
]:
    """Pre-fetch all collections, their pinned members, exclusions, and smart matchers.

    Returns:
    - collections_by_id: mapping of collection_id -> Collection instance
    - pinned_members: mapping of collection_id -> set of pinned product_ids
    - smart_matchers: list of (collection, matcher_func)
    - exclusions: mapping of collection_id -> set of excluded product_ids
    """
    stmt = select(Collection).options(selectinload(Collection.members))
    collections = list((await db.execute(stmt)).scalars().all())

    collections_by_id: dict[UUID, Collection] = {c.id: c for c in collections}

    pinned_members: dict[UUID, set[UUID]] = {
        c.id: {m.product_id for m in c.members} for c in collections
    }

    excl_stmt = select(CollectionExclusion)
    excl_rows = list((await db.execute(excl_stmt)).scalars().all())
    exclusions: dict[UUID, set[UUID]] = {}
    for ex in excl_rows:
        exclusions.setdefault(ex.collection_id, set()).add(ex.product_id)

    now = datetime.now(UTC)
    smart_matchers: list[tuple[Collection, Callable[[Product], bool]]] = []
    for c in collections:
        if c.rule:
            smart_matchers.append((c, matcher(c.rule, now)))

    return collections_by_id, pinned_members, smart_matchers, exclusions


def _collections_for_product(
    product: Product,
    collections_by_id: dict[UUID, Collection],
    pinned_members: dict[UUID, set[UUID]],
    smart_matchers: list[tuple[Collection, Callable[[Product], bool]]],
    exclusions: dict[UUID, set[UUID]],
) -> list[Collection]:
    """Find all collections a product belongs to (pinned or matching smart rule)."""
    matched: list[Collection] = []
    seen_ids: set[UUID] = set()

    # Pinned / manual members (preserves manual collections with no rules)
    for coll_id, members in pinned_members.items():
        if product.id in members:
            coll = collections_by_id.get(coll_id)
            if coll and coll.id not in seen_ids:
                matched.append(coll)
                seen_ids.add(coll.id)

    # Smart rules
    for coll, is_match in smart_matchers:
        if coll.id in seen_ids:
            continue
        # Check exclusion
        if product.id in exclusions.get(coll.id, set()):
            continue
        if is_match(product):
            matched.append(coll)
            seen_ids.add(coll.id)

    return matched


def _add_element(parent: ET.Element, tag: str, text: str | None) -> ET.Element | None:
    if text is None:
        return None
    elem = ET.SubElement(parent, tag)
    elem.text = text
    return elem


async def generate_feed(db: AsyncSession, base_storefront_url: str | None = None) -> bytes:
    """Generate Pinterest Catalog XML feed for all eligible active products."""
    base_url = (base_storefront_url or frontend_base_url()).rstrip("/")

    # Register Google Merchant / Pinterest namespace
    ET.register_namespace("g", PINTEREST_NS)

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")

    store_name = os.getenv("STORE_NAME", "Paintacles")
    _add_element(channel, "title", f"{store_name} Catalog")
    _add_element(channel, "link", base_url)
    _add_element(channel, "description", f"{store_name} product catalog for Pinterest Shopping")

    # Load active products and collection associations
    products = await catalog_repo.list_feed_products(db, channel="pinterest")
    collections_by_id, pinned_members, smart_matchers, exclusions = await _load_collections_index(
        db
    )

    for product in products:
        collections = _collections_for_product(
            product, collections_by_id, pinned_members, smart_matchers, exclusions
        )
        taxonomy = resolve_product_taxonomy(product, collections)

        # Sort product images by position
        sorted_images = sorted(product.images, key=lambda img: img.position)
        default_image = sorted_images[0] if sorted_images else None
        default_image_url = (
            image_service.primary_image_url(default_image.renditions, default_image.url)
            if default_image
            else None
        )

        # Determine variants to export: all listed variants are represented in the feed so
        # out-of-stock items maintain their pin identity with availability="out of stock"
        listed_variants = [v for v in product.variants if rules.is_listed(v)]
        variants_to_export = listed_variants if listed_variants else product.variants[:1]

        for variant in variants_to_export:
            item = ET.SubElement(channel, "item")

            # Unique SKU identifier
            _add_element(item, f"{{{PINTEREST_NS}}}id", variant.sku)
            # Item group id to cluster variants under the same product pin
            _add_element(item, f"{{{PINTEREST_NS}}}item_group_id", product.handle)

            # Product details
            _add_element(item, f"{{{PINTEREST_NS}}}title", product.title)
            description = product.description or product.title
            _add_element(item, f"{{{PINTEREST_NS}}}description", description)

            # Canonical storefront product link with variant param
            link = f"{base_url}/products/{product.handle}?variant={variant.sku}"
            _add_element(item, f"{{{PINTEREST_NS}}}link", link)

            # Variant-specific image or fallback to primary product image
            matched_image = next(
                (img for img in sorted_images if img.variant_id == variant.id),
                None,
            )
            variant_image = (
                image_service.primary_image_url(matched_image.renditions, matched_image.url)
                if matched_image
                else None
            ) or default_image_url
            _add_element(item, f"{{{PINTEREST_NS}}}image_link", variant_image)

            # Additional images (up to 10 distinct, non-empty, not repeating the main image)
            seen_urls = {variant_image} if variant_image else set()
            other_images: list[str] = []
            for img in sorted_images:
                url = image_service.primary_image_url(img.renditions, img.url)
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    other_images.append(url)
                    if len(other_images) == 10:
                        break
            for img_url in other_images:
                _add_element(item, f"{{{PINTEREST_NS}}}additional_image_link", img_url)

            # Pricing and currency
            is_in_stock = rules.is_sellable(variant)
            price_str = f"{variant.price_minor / 100:.2f} USD"
            if variant.compare_at_minor and variant.compare_at_minor > variant.price_minor:
                compare_str = f"{variant.compare_at_minor / 100:.2f} USD"
                _add_element(item, f"{{{PINTEREST_NS}}}price", compare_str)
                _add_element(item, f"{{{PINTEREST_NS}}}sale_price", price_str)
            else:
                _add_element(item, f"{{{PINTEREST_NS}}}price", price_str)

            _add_element(
                item,
                f"{{{PINTEREST_NS}}}availability",
                "in stock" if is_in_stock else "out of stock",
            )
            _add_element(item, f"{{{PINTEREST_NS}}}condition", "new")
            _add_element(item, f"{{{PINTEREST_NS}}}brand", store_name)

            # Taxonomy and collections
            _add_element(
                item,
                f"{{{PINTEREST_NS}}}google_product_category",
                taxonomy["google_product_category"],
            )
            _add_element(item, f"{{{PINTEREST_NS}}}product_type", taxonomy["product_type"])
            _add_element(item, f"{{{PINTEREST_NS}}}custom_label_0", taxonomy["custom_label_0"])
            _add_element(item, f"{{{PINTEREST_NS}}}custom_label_1", taxonomy["custom_label_1"])
            _add_element(item, f"{{{PINTEREST_NS}}}custom_label_2", taxonomy["custom_label_2"])

    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)
