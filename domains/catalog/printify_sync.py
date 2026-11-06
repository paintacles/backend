"""Printify → catalog sync (diff-before-write).

Two sync types, both cheap by construction:

- Content sync (heavy, rare): full product JSON + size guide. Normalizes
  provider-owned fields, hashes the canonical form, and writes ONLY what
  changed (variants upserted/retired, images reconciled, metafields merged).
  Identical payload → zero writes, report only.
- Availability sync (light, frequent): same product fetch, but diffs ONLY
  `is_enabled`/`is_available`/price and writes inventory levels + sync
  flags. Never touches content, images, or local merchandising.

Ownership rule: refresh overwrites `provider/*`, `options`, `size_guide`,
`sync/*` and (on import only) `price_minor`. It NEVER touches `title`,
`description`, `status`, `listed`, or `print_files` — those are ours.
"""

from __future__ import annotations

import hashlib
import html as _html
import json
import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.catalog import category_service, image_service, rules
from domains.catalog import repository as catalog_repo
from domains.catalog.category_matching import CategorySource
from domains.catalog.errors import ProviderPayloadError, SkuConflictError
from domains.catalog.models import Product, ProductImage, ProductStatus, Variant
from domains.catalog.product_types import canonical_option_name
from shared.colour_family import colour_family
from shared.fx import FxRate
from shared.storage import r2

METAFIELDS_VERSION = 1
POD_AVAILABLE_QTY = 999

_SIZE_GUIDE_TABLE_RE = re.compile(
    r'<table[^>]*id=["\']size-guide["\'].*?</table>', re.IGNORECASE | re.DOTALL
)
_BLOCK_TAG_RE = re.compile(
    r"<\s*/?\s*"
    r"(?:p|div|section|article|header|footer|blockquote|ul|ol|table|thead|tbody|tfoot|tr|h[1-6])"
    r"\b[^>]*>",
    re.IGNORECASE,
)
_LINE_TAG_RE = re.compile(r"<\s*/?\s*(?:br|hr)\b[^>]*>", re.IGNORECASE)
_LIST_ITEM_RE = re.compile(r"<\s*li\b[^>]*>", re.IGNORECASE)
_LIST_ITEM_END_RE = re.compile(r"<\s*/\s*li\b[^>]*>", re.IGNORECASE)
_CELL_TAG_RE = re.compile(r"<\s*/?\s*(?:td|th)\b[^>]*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_INLINE_SPACE_RE = re.compile(r"[^\S\n]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def strip_size_guide_table(description: str) -> str:
    return _SIZE_GUIDE_TABLE_RE.sub("", description or "")


def html_to_text(value: str) -> str:
    """Plain text with paragraph and list line breaks kept.

    Printify separates sections and bullets with `<br/>` rather than block tags. Collapsing
    every whitespace run glued "Product features" to its bullets, so block tags become
    paragraph breaks, line tags a single break, `<li>` items get a bullet, and inline tags
    disappear.
    """
    text = _BLOCK_TAG_RE.sub("\n\n", value or "")
    text = _LINE_TAG_RE.sub("\n", text)
    text = _LIST_ITEM_RE.sub("\n- ", text)
    # The next `<li>` or the list's closing tag supplies the break, so a closing one adds none.
    text = _LIST_ITEM_END_RE.sub("", text)
    text = _CELL_TAG_RE.sub(" ", text)
    text = _html.unescape(_TAG_RE.sub("", text))
    lines = []
    for line in text.splitlines():
        line = _INLINE_SPACE_RE.sub(" ", line).strip()
        # `<li>- item` (the marker is in the text too) must not read "- - item".
        lines.append(line[2:] if line.startswith("- - ") else line)
    return _BLANK_LINES_RE.sub("\n\n", "\n".join(lines)).strip()


def description_clean(raw_html: str) -> str:
    return html_to_text(strip_size_guide_table(raw_html))


def legacy_description_clean(raw_html: str) -> str:
    """What `description_clean` returned before it kept line breaks.

    Only the description repair uses this: matching a stored value against it proves the
    value is still sync output, not an owner's edit.
    """
    text = _TAG_RE.sub(" ", strip_size_guide_table(raw_html))
    return re.sub(r"\s+", " ", _html.unescape(text)).strip()


def recleaned_description(stored: str | None, raw_html: str) -> str | None:
    """The re-cleaned text when `stored` is still the old flattened sync output.

    Returns None when the description is already current, absent, or no longer matches the
    legacy output (an owner edited it, or the provider text changed since import). Callers
    write the returned value; this function never mutates the product.
    """
    if not stored:
        return None
    cleaned = description_clean(raw_html)
    if not cleaned or cleaned == stored:
        return None
    return cleaned if stored == legacy_description_clean(raw_html) else None


def slug_for(title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (title or "product").lower()).strip("-")[:180]
    return base or "product"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def content_hash(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def normalize_options(raw_options: list[dict]) -> tuple[list[dict], dict[int, tuple[str, str]]]:
    """Returns (public options, value_id → (option_name, value_title))."""
    public: list[dict] = []
    by_value: dict[int, tuple[str, str]] = {}
    for option in raw_options or []:
        name = canonical_option_name(str(option.get("name", "")), str(option.get("type", "")))
        values = []
        for value in option.get("values", []) or []:
            if not isinstance(value, dict) or value.get("id") is None:
                continue
            vid = int(value["id"])
            title = str(value.get("title", ""))
            colors = value.get("colors") or []
            hex_code = str(colors[0]) if colors else None
            values.append({"id": vid, "title": title, "hex": hex_code})
            by_value[vid] = (name, title)
        public.append({"name": name, "type": str(option.get("type", "")), "values": values})
    return public, by_value


def print_positions_by_variant(raw: dict) -> dict[str, list[str]]:
    """variant id -> the print positions (front, back, ...) the product prints on.

    Printify groups variants per print area; a variant's positions are the
    placeholder positions of the first group that lists it. Only positions that
    actually carry a printable file count: a placeholder without an image is an
    unused surface, and one whose layers are text only cannot be ordered at all
    (order print areas take image URLs, and text has no file). Orders map their
    files onto the positions in sequence, so a position whose file cannot be
    sent would pair the next file with the wrong surface. Order is preserved.
    """
    out: dict[str, list[str]] = {}
    for area in raw.get("print_areas", []) or []:
        if not isinstance(area, dict):
            continue
        positions: list[str] = []
        for placeholder in area.get("placeholders", []) or []:
            pos = placeholder.get("position") if isinstance(placeholder, dict) else None
            if not (isinstance(pos, str) and pos and pos not in positions):
                continue
            has_file = any(
                isinstance(img, dict) and img.get("id") and str(img.get("src", "")).strip()
                for img in placeholder.get("images") or []
            )
            if has_file:
                positions.append(pos)
        for vid in area.get("variant_ids", []) or []:
            out.setdefault(str(vid), positions)
    return out


def _placement_name(position: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", position.lower()).strip("_")[:32]


def print_artwork(raw: dict) -> list[dict]:
    """The design file placed on each print position (front, back, ...).

    Printify lists the uploaded design (not the mockup) under
    print_areas[].placeholders[].images[]. A product can place different files for
    different variants (light art on dark shirts); the group covering the most
    variants supplies the one file kept per position. Text layers carry no file.
    """
    areas = [a for a in raw.get("print_areas", []) or [] if isinstance(a, dict)]
    areas.sort(key=lambda a: len(a.get("variant_ids", []) or []), reverse=True)
    out: dict[str, dict] = {}
    for area in areas:
        for placeholder in area.get("placeholders", []) or []:
            if not isinstance(placeholder, dict) or not isinstance(
                placeholder.get("position"), str
            ):
                continue
            placement = _placement_name(placeholder["position"])
            if not placement or placement in out:
                continue
            for img in placeholder.get("images", []) or []:
                if isinstance(img, dict) and img.get("id") and str(img.get("src", "")).strip():
                    out[placement] = {
                        "placement": placement,
                        "printify_image_id": str(img["id"]),
                        "name": str(img.get("name", "") or ""),
                        "type": str(img.get("type", "") or ""),
                        "src": str(img["src"]),
                    }
                    break
    return [out[p] for p in sorted(out)]


def normalize_product(
    raw: dict, size_guide: dict | None, blueprint_title: str | None = None
) -> dict:
    """Pure: Printify product JSON → normalized plan (no DB touched).

    `blueprint_title` is the supplier catalog's name for the blank ("Ceramic Mug 11oz"); the
    product type is read from it. None when it could not be fetched."""
    options, by_value = normalize_options(raw.get("options", []) or [])
    hex_of = {
        val["title"]: val["hex"]
        for o in options
        if o["name"] == "Color"
        for val in o["values"]
        if val.get("hex")
    }
    economy_eligible = bool(raw.get("is_economy_shipping_eligible", False))
    variants = []
    for v in raw.get("variants", []) or []:
        if not isinstance(v, dict) or v.get("id") is None:
            continue
        resolved = {
            by_value[oid][0]: by_value[oid][1]
            for oid in (v.get("options", []) or [])
            if oid in by_value
        }
        variants.append(
            {
                "provider_variant_id": str(v["id"]),
                "sku": str(v.get("sku", "")),
                "title": str(v.get("title", "")),
                "price_minor": int(v.get("price", 0) or 0),
                "cost_minor": int(v.get("cost", 0) or 0),
                "grams": int(v.get("grams", 0) or 0),
                "is_enabled": bool(v.get("is_enabled", False)),
                "is_default": bool(v.get("is_default", False)),
                "is_available": bool(v.get("is_available", False)),
                "express_eligible": bool(v.get("is_printify_express_eligible", False)),
                "economy_eligible": economy_eligible,
                "options": resolved,
                "colour_family": colour_family(hex_of.get(resolved.get("Color", ""))),
            }
        )
    images = []
    for img in raw.get("images", []) or []:
        if not isinstance(img, dict) or not img.get("src"):
            continue
        images.append(
            {
                "mockup_id": str(img.get("mockup_id", "")),
                "src": str(img["src"]),
                "variant_ids": [int(i) for i in (img.get("variant_ids", []) or [])],
                "position": str(img.get("position", "other")),
                "is_default": bool(img.get("is_default", False)),
            }
        )
    external = raw.get("external", {}) if isinstance(raw.get("external"), dict) else {}
    return {
        "printify_product_id": str(raw.get("id", "")),
        "title": str(raw.get("title", "")),
        "description_clean": description_clean(str(raw.get("description", "") or "")),
        "blueprint_id": raw.get("blueprint_id"),
        "blueprint_title": blueprint_title,
        "print_provider_id": raw.get("print_provider_id"),
        "shop_id": raw.get("shop_id"),
        "handle": str(external.get("handle", "") or ""),
        "tags": [str(t) for t in (raw.get("tags", []) or [])],
        "safety_information": str(raw.get("safety_information", "") or ""),
        "visible": bool(raw.get("visible", True)),
        "is_deleted": bool(raw.get("is_deleted", False)),
        "is_locked": bool(raw.get("is_locked", False)),
        "express": {
            "eligible": bool(raw.get("is_printify_express_eligible", False)),
            "enabled": bool(raw.get("is_printify_express_enabled", False)),
            "economy_eligible": bool(raw.get("is_economy_shipping_eligible", False)),
            "economy_enabled": bool(raw.get("is_economy_shipping_enabled", False)),
        },
        "options": options,
        "size_guide": size_guide,
        "variants": variants,
        "images": images,
        "print_positions": print_positions_by_variant(raw),
        "artwork": print_artwork(raw),
        "updated_at": str(raw.get("updated_at", "") or ""),
    }


def with_blueprint_title(norm: dict, title: str | None) -> dict:
    """The plan read with this blueprint title. A refresh whose blueprint lookup failed passes
    the title stored by the last good sync, so one failed call never clears a product's clues."""
    return {**norm, "blueprint_title": title}


def _hashable_norm(norm: dict) -> dict:
    # Everything a refresh may write or act on belongs here: a field missing
    # from the hash makes "unchanged" lie about it (a provider-side delete or a
    # print-provider swap would never reach the catalog).
    return {
        "title": norm["title"],
        "description_clean": norm["description_clean"],
        "options": norm["options"],
        "size_guide": norm["size_guide"],
        "variants": norm["variants"],
        "images": norm["images"],
        # Bumped when image rows gained the variants they apply to: it makes the next refresh
        # of every product rewrite its images once, which is how existing products backfill.
        "image_links": 1,
        # Bumped when rows began storing their supplier source and the reconcile began
        # repairing duplicates: one refresh per product backfills and collapses them.
        "image_assets": 1,
        # Bumped when the sync began storing canonical option names and colour families from
        # the same payload: one full refresh per product backfills them. (The category is not
        # part of the payload: it depends on the owner's word lists, see category_service.)
        "taxonomy": 1,
        # Bumped when refreshes began carrying the primary-variant flag onto existing variants:
        # products whose primary moved before that were stamped "unchanged" with the old flag.
        "default_flag": 1,
        "visible": norm["visible"],
        "is_deleted": norm["is_deleted"],
        "is_locked": norm["is_locked"],
        "print_provider_id": norm["print_provider_id"],
        "blueprint_id": norm["blueprint_id"],
        # Refreshes write these onto the variant mappings (see _ensure_maps).
        "print_positions": norm["print_positions"],
        # Which design file sits on which position (the signed-looking src is not stable).
        "artwork": [(a["placement"], a["printify_image_id"]) for a in norm["artwork"]],
    }


def _assert_importable(norm: dict) -> None:
    """Reject a payload that would write a bad row. Runs before any write, so a
    rejected sync leaves the catalog exactly as it was.

    - price <= 0: a missing provider price normalizes to 0 and would sell free.
    - empty SKU: the unique SKU index would crash the flush on the second one.
    - duplicate SKUs inside the payload: same crash, and the pre-checks that
      compare against the database cannot see it.
    """
    seen: set[str] = set()
    for v in norm["variants"]:
        if not v["is_enabled"]:
            continue
        pid = v["provider_variant_id"]
        if v["price_minor"] <= 0:
            raise ProviderPayloadError(f"variant {pid} has no positive price")
        if not v["sku"]:
            raise ProviderPayloadError(f"variant {pid} has no sku")
        if v["sku"] in seen:
            raise ProviderPayloadError(f"duplicate sku in payload: {v['sku']}")
        seen.add(v["sku"])


def _default_image_alt(title: str, img: dict) -> str:
    """A customer-facing, SEO-friendly alt description for a supplier mockup.

    Never names the supplier or uses 'print on demand' (see AGENTS.md rule).
    Format: '{Product Title} - {Position} View | Paintacles' or '{Product Title} | Paintacles'.
    """
    pos = str(img.get("position") or "").strip().lower()
    if pos and pos not in {"other", "default"}:
        return f"{title} - {pos.title()} View | Paintacles"
    if img.get("is_default"):
        return f"{title} - Main View | Paintacles"
    return f"{title} | Paintacles"


def is_supplier_mockup_id(alt: str | None, product: Product | None = None) -> bool:
    """Whether an alt string is actually an internal supplier mockup id.

    Identity is historical: before provider_mockup_id was decoupled, Printify's
    mockup id was stored in `ProductImage.alt`. Legacy rows may still carry it.
    """
    if not alt:
        return False
    if product:
        if any(alt == i.provider_mockup_id for i in product.images if i.provider_mockup_id):
            return True
        meta = (product.metafields or {}).get("images_meta", {}) or {}
        if alt in set(meta.get("imported_ids", [])):
            return True
        provider = (product.metafields or {}).get("provider", {}) or {}
        pid = provider.get("printify_product_id")
        if pid and (alt == str(pid) or alt.startswith(f"{pid}_")):
            return True
    return bool(re.match(r"^[0-9a-f]{24}_", alt))


def alt_from_mockup_or_position(
    title: str,
    mockup_id: str | None = None,
    source_url: str | None = None,
    position: int = 0,
) -> str:
    """Derive a customer-facing SEO alt description when raw provider payload is absent.

    Parses the camera angle from Printify's source URL (?camera_label=...) or the
    mockup id suffix (e.g. '_front', '_back', '_person-1-front').
    """
    label: str | None = None
    if source_url and "camera_label=" in source_url:
        match = re.search(r"[?&]camera_label=([^&#]+)", source_url)
        if match:
            label = match.group(1).strip()
    if not label and mockup_id:
        parts = mockup_id.split("_")
        if len(parts) >= 4:
            cand = parts[-1].strip()
            if not cand.isdigit():
                label = cand
    if label:
        clean = label.replace("-", " ").strip().lower()
        if clean not in {"other", "default"}:
            if clean == "size chart":
                return f"{title} - Size Chart | Paintacles"
            return f"{title} - {clean.title()} View | Paintacles"
    if position == 0:
        return f"{title} - Main View | Paintacles"
    return f"{title} | Paintacles"


def _supplier_rows(product: Product, norm: dict, wanted: set[str]) -> list[ProductImage]:
    """Product-level rows the supplier owns. Identity is the mockup id stored in
    `provider_mockup_id` (with fallback to `alt` for legacy rows).

    `imported_ids` covers rows written by older syncs; the product-id prefix covers mockups
    the supplier added after the first import (the bug that duplicated them). Variant-linked
    rows never match; an owner upload matches only if its mockup id reuses a supplier mockup id.
    """
    meta = (product.metafields or {}).get("images_meta", {}) or {}
    prev_ids = set(meta.get("imported_ids", []))
    prefix = f"{norm['printify_product_id']}_"
    out = []
    for row in product.images:
        if row.variant_id is not None:
            continue
        mock = row.provider_mockup_id or row.alt or ""
        if mock in wanted or mock in prev_ids or mock.startswith(prefix):
            out.append(row)
    return out


def _supplier_row_ids(product: Product) -> tuple[set[str], str]:
    meta = (product.metafields or {}).get("images_meta", {}) or {}
    provider = (product.metafields or {}).get("provider", {}) or {}
    return set(meta.get("imported_ids", [])), f"{provider.get('printify_product_id') or ''}_"


def _unmirrored_count(product: Product) -> int:
    """Sync-managed rows whose supplier source is unknown or not mirrored yet.

    A legacy mirrored row has bytes in R2 but no recorded source, so a mirroring refresh
    must look at it once to prove the copy still matches the supplier."""
    prev_ids, prefix = _supplier_row_ids(product)
    return sum(
        1
        for i in product.images
        if i.variant_id is None
        and (
            (i.provider_mockup_id or i.alt or "") in prev_ids
            or (i.provider_mockup_id or i.alt or "").startswith(prefix)
        )
        and (i.source_url is None or not image_service.is_mirrored_url(i.url))
    )


def _legacy_mirror_count(product: Product) -> int:
    """Supplier rows copied to R2 before `source_url` existed.

    They have bytes in R2 but no recorded source, so a refresh must look at them once to
    prove the copy still matches. Keeping the old mirror when that lookup fails is safer
    than switching a working picture to an external URL that may be unreachable."""
    prev_ids, prefix = _supplier_row_ids(product)
    return sum(
        1
        for i in product.images
        if i.variant_id is None
        and (
            (i.provider_mockup_id or i.alt or "") in prev_ids
            or (i.provider_mockup_id or i.alt or "").startswith(prefix)
        )
        and i.source_url is None
        and image_service.is_mirrored_url(i.url)
    )


def _pick_sync_images(images: list[dict]) -> list[dict]:
    def rank(img: dict) -> tuple[int, int]:
        pos = {"front": 0, "back": 1}.get(img["position"], 2)
        return (0 if img["is_default"] else 1, pos)

    return sorted(images, key=rank)


def _metafields(norm: dict, previous: dict | None, now: str) -> dict:
    prev = previous if isinstance(previous, dict) else {}
    prev_sync = prev.get("sync", {}) if isinstance(prev.get("sync"), dict) else {}
    merged = {
        "version": METAFIELDS_VERSION,
        "provider": {
            "printify_product_id": norm["printify_product_id"],
            "blueprint_id": norm["blueprint_id"],
            "blueprint_title": norm["blueprint_title"],
            "print_provider_id": norm["print_provider_id"],
            "shop_id": norm["shop_id"],
            "handle": norm["handle"],
            "is_locked": norm["is_locked"],
        },
        "options": norm["options"],
        "size_guide": norm["size_guide"],
        "safety_information": norm["safety_information"],
        "tags": norm["tags"],
        "express": norm["express"],
        "images_meta": prev.get("images_meta", {}),
        # Print positions Printify has a design on; the artwork flags compare against it.
        "artwork_expected": [a["placement"] for a in norm["artwork"]],
        "sync": {
            **{k: v for k, v in prev_sync.items() if k in ("manage_price",)},
            "last_synced_at": now,
            "last_content_hash": content_hash(_hashable_norm(norm)),
            "provider_updated_at": norm["updated_at"],
        },
    }
    # Preserve any local-only keys merchants may keep (e.g. "merch").
    for key, value in prev.items():
        if key not in merged:
            merged[key] = value
    return merged


async def find_local_product(db: AsyncSession, printify_product_id: str) -> Product | None:
    """Local product linked to a Printify id, or None. Pages through the whole
    catalog (no backend-specific JSON operators), stopping at the first match."""
    async for page in catalog_repo.iter_products(db):
        for product in page:
            provider = (product.metafields or {}).get("provider", {}) or {}
            if str(provider.get("printify_product_id", "")) == str(printify_product_id):
                return product
    return None


def _below_cost_count(product: Product) -> int:
    """Listed variants whose retail price is at or under production cost. Surfaced
    in every sync report so a provider cost rise is seen the moment it is synced."""
    return sum(1 for v in product.variants if rules.is_listed(v) and rules.is_below_cost(v))


def _variant_options(variant: Variant) -> dict:
    opts = (variant.attributes or {}).get("options", {})
    return opts if isinstance(opts, dict) else {}


def _public_images(product: Product, listed: list[Variant]) -> list[dict]:
    """The storefront's pictures, each with the listed variants it is for.

    A picture the supplier made for variants that are all unlisted is left out: with no
    variant left it would read as shared and show on every colour. A picture the supplier
    never tied to a variant (an owner upload) is shared and keeps an empty list."""
    by_provider = {
        str((v.attributes or {}).get("provider_variant_id")): v.id
        for v in listed
        if (v.attributes or {}).get("provider_variant_id")
    }
    listed_ids = {v.id for v in listed}
    out = []
    for i in product.images:
        ids = [by_provider[p] for p in map(str, i.provider_variant_ids or []) if p in by_provider]
        if i.variant_id in listed_ids and i.variant_id not in ids:
            ids.append(i.variant_id)
        if not ids and (i.provider_variant_ids or i.variant_id):
            continue
        alt = i.alt
        mock_id = getattr(i, "provider_mockup_id", None)
        if not alt or (mock_id and alt == mock_id) or is_supplier_mockup_id(alt, product):
            effective_mock = mock_id or (alt if is_supplier_mockup_id(alt, product) else None)
            alt = alt_from_mockup_or_position(
                product.title,
                mockup_id=effective_mock,
                source_url=i.source_url,
                position=i.position,
            )
        out.append(
            {
                "url": image_service.primary_image_url(i.renditions, i.url),
                "alt": alt,
                "position": i.position,
                "width": i.width_px,
                "height": i.height_px,
                "renditions": list(i.renditions or []),
                "thumbhash": i.thumbhash,
                "variant_ids": [str(v) for v in ids],
            }
        )
    return out


def _public_category(product: Product) -> dict | None:
    """The product's category as customers may see it: not the fallback, and not one the owner
    hid (its page is unavailable, so there is nothing to link to)."""
    category = product.category
    if category is None or category.is_fallback or not category.visible:
        return None
    return {
        "id": category.id,
        "uid": category.uid,
        "slug": category.slug,
        "handle": category.handle,
        "name": category.name,
    }


def present_public(product: Product, rate: FxRate | None = None, currency: str = "USD") -> dict:
    """Storefront view: no provider ids, cost, sync internals, or safety raw.

    Requires `variants`/`images` preloaded (all repository getters do this);
    never call with a bare `select()` row in async context. Prices are the USD price
    converted with `rate` (None = USD) by the one conversion function every surface uses;
    a currency without a fresh rate still renders, with every variant unavailable.
    """
    meta = product.metafields or {}
    options = meta.get("options", []) if isinstance(meta.get("options"), list) else []
    size_guide = meta.get("size_guide")
    listed = [v for v in product.variants if rules.is_listed(v)]

    def reason_for(v: Variant) -> str | None:
        return rules.unavailable_reason(v, None, rate, currency=currency)

    variants = [
        {
            "id": str(v.id),
            "sku": v.sku,
            "title": v.title,
            "price_minor": rules.price_for(v, rate) if rate or currency == "USD" else None,
            "compare_at_minor": rules.compare_at_for(v, rate)
            if rate or currency == "USD"
            else None,
            "options": {str(k): str(val) for k, val in _variant_options(v).items()},
            "position": v.position,
            "is_default": bool((v.attributes or {}).get("is_default", False)),
            # Same rule checkout enforces, so the storefront never offers a
            # variant that checkout will refuse.
            "available": reason_for(v) is None,
            "unavailable_reason": reason_for(v),
        }
        for v in listed
    ]
    # Option values are shared across variants; show only those a listed variant
    # still uses. Skipped when no variant carries option data (manual products).
    used = {(name, title) for v in listed for name, title in _variant_options(v).items()}
    if used:
        options = [
            {**o, "values": kept}
            for o in options
            if (
                kept := [
                    val for val in o.get("values", []) if (o.get("name"), val.get("title")) in used
                ]
            )
        ]
    return {
        "id": str(product.id),
        "slug": product.slug,
        "uid": product.uid,
        "handle": product.handle,
        "title": product.title,
        "description": product.description,
        "status": product.status.value,
        "category": _public_category(product),
        "rating_avg": None if product.rating_avg is None else float(product.rating_avg),
        "rating_count": product.rating_count or 0,
        "options": options,
        "size_guide": size_guide,
        "currency": currency,
        "available": any(v["available"] for v in variants),
        "price_from_minor": min(
            (v["price_minor"] for v in variants if v["available"]), default=None
        ),
        "variants": sorted(variants, key=lambda v: v["position"]),
        "images": _public_images(product, listed),
    }


async def _mirror_image(url: str) -> str:
    """Copy a Printify mockup URL to R2. Raises on any failure; callers keep the source URL.

    Same rules as the resize sweep (https, allowlisted host, no redirects, size ceiling): the URL
    comes from a provider payload and is not trusted to name where we connect."""
    from core.config import image_max_source_bytes
    from domains.catalog.schemas import _allowed_image_hosts
    from shared import safe_fetch
    from shared.storage import r2

    data, content_type = await safe_fetch.fetch(
        url, allowed_hosts=_allowed_image_hosts(), max_bytes=image_max_source_bytes()
    )
    content_type = content_type or "image/jpeg"
    ext = r2.ALLOWED_CONTENT_TYPES.get(content_type, "jpg")
    r2.validate_upload(
        data, content_type if content_type in r2.ALLOWED_CONTENT_TYPES else "image/jpeg"
    )
    key = f"printify/{hashlib.sha256(data).hexdigest()}.{ext}"
    await r2.aput_bytes(key, data, content_type)
    return r2.public_url(key)


MAX_ARTWORK_BYTES = 100 * 1024 * 1024


async def _fetch_artwork(url: str, declared_type: str) -> tuple[bytes, str]:
    """Download one design file. Returns (bytes, content type).

    The URL comes from the provider payload, so it gets the same treatment as a product image
    (https, allowlisted host, no redirects, size ceiling). Design files live on a different host
    from mockups, so they have their own list: ARTWORK_HOST_ALLOWLIST."""
    import httpx2

    from domains.catalog.schemas import _allowed_artwork_hosts
    from shared import safe_fetch
    from shared.storage import r2

    data, content_type = await safe_fetch.fetch(
        url,
        allowed_hosts=_allowed_artwork_hosts(),
        max_bytes=MAX_ARTWORK_BYTES,
        timeout=httpx2.Timeout(60.0, connect=5.0),
    )
    if content_type not in r2.ALLOWED_CONTENT_TYPES:
        content_type = declared_type
    return data, content_type


async def pending_artwork(db: AsyncSession, product: Product, norm: dict) -> list[dict]:
    """Design files Printify has that we do not hold yet: no file for the position, or
    a different file than the one we fetched. A position an admin uploaded is theirs
    and is never pending."""
    from domains.catalog import artwork_service

    pending = []
    for art in norm["artwork"]:
        current = await artwork_service.latest_for_placement(db, product.id, art["placement"])
        if current is None or (
            current.source == "printify"
            and (current.meta or {}).get("printify_image_id") != art["printify_image_id"]
        ):
            pending.append(art)
    return pending


async def sync_artwork(db: AsyncSession, product: Product, norm: dict) -> dict:
    """Fetch the design files Printify placed on the product into our storage. Best
    effort per file: a failure is counted and logged, never fails the sync, and the
    product simply stays flagged as missing that artwork until a later refresh."""
    import httpx2

    from domains.catalog import artwork_service
    from shared import safe_fetch
    from shared.storage import r2

    fetched = 0
    failed: list[str] = []
    for art in await pending_artwork(db, product, norm):
        try:
            data, content_type = await _fetch_artwork(art["src"], art["type"])
            await artwork_service.upload_asset(
                db,
                product.id,
                art["placement"],
                data,
                content_type,
                source="printify",
                check_owner=False,
                meta={"printify_image_id": art["printify_image_id"], "name": art["name"]},
            )
            fetched += 1
        except (httpx2.HTTPError, safe_fetch.FetchError, r2.StorageError, ValueError) as exc:
            artwork_service.log.warning(
                "artwork fetch failed for product %s (%s): %s", product.id, art["placement"], exc
            )
            failed.append(art["placement"])
    return {"artwork_fetched": fetched, "artwork_failed": failed}


async def import_printify_product(
    db: AsyncSession,
    raw: dict,
    size_guide: dict | None,
    *,
    blueprint_title: str | None = None,
    mirror_images: bool = False,
    fetch_artwork: bool = False,
) -> tuple[Product, dict]:
    """Create a product from Printify JSON. Raises SkuConflictError."""
    from domains.catalog.errors import SkuConflictError

    norm = normalize_product(raw, size_guide, blueprint_title)
    _assert_importable(norm)
    slug = slug_for(norm["title"])
    enabled = [v for v in norm["variants"] if v["is_enabled"]]
    taken = await catalog_repo.skus_exist(db, [v["sku"] for v in enabled if v["sku"]])
    if taken:
        raise SkuConflictError(min(taken))
    now = datetime.now(UTC).isoformat()
    ordered = sorted(enabled, key=lambda v: (not v["is_default"], v["provider_variant_id"]))
    picked = _pick_sync_images(norm["images"])
    meta = _metafields(norm, None, now)
    meta["images_meta"] = {
        "total": len(norm["images"]),
        "imported": len(picked),
        "imported_ids": [i["mockup_id"] for i in picked],
        "mirrored": 0,
    }
    meta["sync"].update(
        {
            "provider_enabled_count": len(enabled),
            "provider_available_count": sum(1 for v in enabled if v["is_available"]),
            "skipped_disabled": len(norm["variants"]) - len(enabled),
        }
    )
    product = Product(
        slug=slug,
        uid=await catalog_repo.free_uid(db, Product),
        title=norm["title"],
        description=norm["description_clean"],
        metafields=meta,
        category_source=CategorySource.AUTO.value,
    )
    await category_service.assign_auto(db, product)
    db.add(product)
    await db.flush()
    for position, v in enumerate(ordered):
        db.add(
            Variant(
                product_id=product.id,
                sku=v["sku"],
                title=v["title"],
                price_minor=v["price_minor"],
                attributes={
                    "provider": "printify",
                    "provider_variant_id": v["provider_variant_id"],
                    "options": v["options"],
                    "grams": v["grams"],
                    "cost_minor": v["cost_minor"],
                    "provider_price_minor": v["price_minor"],
                    "express_eligible": v["express_eligible"],
                    "economy_eligible": v["economy_eligible"],
                    "colour_family": v["colour_family"],
                    "is_default": v["is_default"],
                    "provider_enabled": True,
                    "provider_available": v["is_available"],
                    "listed": True,
                },
                position=position,
            )
        )
    picked = _pick_sync_images(norm["images"])
    mirrored = 0
    mirrored_ids: list[str] = []
    for position, img in enumerate(picked):
        url = img["src"]
        if mirror_images:
            try:
                url = await _mirror_image(img["src"])
                mirrored += 1
                mirrored_ids.append(img["mockup_id"])
            except Exception:  # noqa: BLE001 — mirror is best-effort; source URL stays
                url = img["src"]
        db.add(
            ProductImage(
                product_id=product.id,
                url=url,
                source_url=img["src"],
                provider_mockup_id=img["mockup_id"],
                alt=_default_image_alt(product.title, img),
                position=position,
                provider_variant_ids=[str(i) for i in img["variant_ids"]],
            )
        )
    await image_service.kick(db)
    meta = dict(product.metafields or {}) if isinstance(product.metafields, dict) else {}
    images_meta = dict(meta.get("images_meta", {}) or {})
    images_meta.update(
        {
            "total": len(norm["images"]),
            "imported": len(picked),
            "imported_ids": [i["mockup_id"] for i in picked],
            "mirrored": mirrored,
            "mirrored_ids": mirrored_ids,
        }
    )
    meta["images_meta"] = images_meta
    product.metafields = meta
    await catalog_repo.save(db, product)
    await db.refresh(product, attribute_names=["variants", "images"])
    await _ensure_maps(db, product, norm)
    report = {
        "unchanged": False,
        "variants_imported": len(ordered),
        "skipped_disabled": len(norm["variants"]) - len(enabled),
        "images_imported": len(picked),
        "images_mirrored": mirrored,
        "below_cost": _below_cost_count(product),
    }
    if fetch_artwork:
        report.update(await sync_artwork(db, product, norm))
        await db.refresh(product, attribute_names=["artwork_revisions"])
    report["print_files_wired"] = await wire_print_files(db, product)
    return product, report


def _variant_refs(norm: dict, provider_variant_id: str) -> dict:
    """The Printify ids an order line needs, from the product as Printify reports it."""
    refs: dict = {"product_id": norm["printify_product_id"]}
    for key in ("blueprint_id", "print_provider_id"):
        if isinstance(norm.get(key), int):
            refs[key] = norm[key]
    positions = norm["print_positions"].get(str(provider_variant_id))
    if positions:
        refs["print_positions"] = positions
    return refs


async def _ensure_maps(db: AsyncSession, product: Product, norm: dict) -> int:
    """Create empty ProviderVariantMap rows for mapped variants and keep their
    provider refs current. The artwork flow owns `print_files`: existing rows
    never have them overwritten, only `provider_refs` is refreshed."""
    from domains.fulfillment import repository as fulfillment_repo
    from domains.fulfillment.models import ProviderVariantMap

    mapped: list[tuple[Variant, str]] = []
    for variant in product.variants:
        attrs = variant.attributes or {}
        if attrs.get("provider") == "printify" and attrs.get("provider_variant_id"):
            mapped.append((variant, str(attrs["provider_variant_id"])))
    # One read for every mapping and one flush for every write. A lookup, an insert and a
    # refresh per variant made a 91-variant publish run past Printify's webhook timeout.
    existing = {
        row.variant_id: row
        for row in await fulfillment_repo.list_maps(db, [variant.id for variant, _ in mapped])
        if row.provider == "printify"
    }
    created = 0
    for variant, provider_variant_id in mapped:
        refs = _variant_refs(norm, provider_variant_id)
        row = existing.get(variant.id)
        if row is None:
            db.add(
                ProviderVariantMap(
                    variant_id=variant.id,
                    provider="printify",
                    provider_variant_id=provider_variant_id,
                    print_files={"urls": []},
                    provider_refs=refs,
                )
            )
            created += 1
        elif (row.provider_refs or {}) != refs:
            row.provider_refs = refs
    await db.flush()
    await _queue_shipping_sync(db, norm)
    return created


async def wire_print_files(db: AsyncSession, product: Product) -> int:
    """Fill the print files a product's printify maps still miss, from stored artwork.

    Maps are created with no files (`_ensure_maps`), and nothing else ever wrote
    them, so a freshly mirrored product could never pass the sellability gate
    ("no provider mapping with print files") until an operator set them by hand.
    For each still-empty map, the product's current file at each of the map's
    print positions becomes the map's file list, in positions order — order
    lines zip files onto positions in sequence. A position whose design has not
    been fetched (or that carries only text layers, which hold no file) leaves
    the whole map unwired: the readiness gate then refuses with its truthful
    reason, and a later refresh wires it once the file arrives.

    Never overwrites: an operator-written mapping is not the sync's to change.
    """
    from domains.catalog import artwork_service
    from domains.fulfillment import repository as fulfillment_repo
    from shared.storage import r2
    from shared.storage.errors import StorageUnavailableError

    # Variant ids come from a query, not the relationship: the caller may have
    # refreshed the product, which expires relationships and a lazy load here
    # would run outside greenlet context.
    result = await db.execute(select(Variant.id).where(Variant.product_id == product.id))
    maps = await fulfillment_repo.list_maps(db, list(result.scalars()))
    # Every variant prints on the same few positions: look each one's file up once.
    current: dict[str, object] = {}
    wired = 0
    for map_row in maps:
        if map_row.provider != "printify" or (map_row.print_files or {}).get("urls"):
            continue
        positions = (map_row.provider_refs or {}).get("print_positions") or []
        if not positions:
            continue
        urls: list[str] = []
        for position in positions:
            placement = _placement_name(position)
            if placement not in current:
                current[placement] = await artwork_service.latest_for_placement(
                    db, product.id, placement
                )
            asset = current[placement]
            if asset is None:
                urls = []  # cannot order a surface whose file we do not hold
                break
            try:
                urls.append(r2.public_url(asset.storage_key))
            except StorageUnavailableError:
                urls = []  # storage unpublished: leave the gate to speak for it
                break
        if not urls:
            continue
        map_row.print_files = {"urls": urls}
        wired += 1
    if wired:
        await db.flush()
    return wired


async def _queue_shipping_sync(db: AsyncSession, norm: dict) -> None:
    """A product whose (blueprint, print provider) has no saved shipping rates gets a sync
    queued in this transaction, so its fallback exists before the next daily run."""
    from domains.fulfillment import repository as fulfillment_repo
    from domains.ops import service as ops_service

    blueprint, provider = norm.get("blueprint_id"), norm.get("print_provider_id")
    if not isinstance(blueprint, int) or not isinstance(provider, int):
        return
    if (blueprint, provider) in await fulfillment_repo.last_synced(db, "printify"):
        return
    await ops_service.enqueue_once(
        db, "sync.printify_shipping", {}, dedupe_key=f"shipping:{blueprint}:{provider}"
    )


def _variant_by_provider_id(product: Product) -> dict[str, Variant]:
    out = {}
    for variant in product.variants:
        pid = (variant.attributes or {}).get("provider_variant_id")
        if pid:
            out[str(pid)] = variant
    return out


async def apply_content_sync(
    db: AsyncSession,
    product: Product,
    raw: dict,
    size_guide: dict | None,
    *,
    blueprint_title: str | None = None,
    mirror_images: bool = False,
    fetch_artwork: bool = False,
) -> dict:
    """Content sync: write ONLY changed rows. Returns a report dict."""
    norm = normalize_product(raw, size_guide, blueprint_title)
    if blueprint_title is None:
        stored = ((product.metafields or {}).get("provider", {}) or {}).get("blueprint_title")
        norm = with_blueprint_title(norm, stored if isinstance(stored, str) else None)
    prev_sync = (product.metafields or {}).get("sync", {}) or {}
    provider_deleted = norm["is_deleted"]
    # A payload with no pictures is far more likely to be a bad read than an owner who
    # removed every mockup. Refuse before the first write rather than empty the gallery.
    if not provider_deleted and not norm["images"]:
        prefix = f"{norm['printify_product_id']}_"
        prev_ids = set(
            ((product.metafields or {}).get("images_meta", {}) or {}).get("imported_ids", [])
        )
        if any(
            row.variant_id is None
            and (
                (row.provider_mockup_id or row.alt or "") in prev_ids
                or (row.provider_mockup_id or row.alt or "").startswith(prefix)
            )
            for row in product.images
        ):
            raise ProviderPayloadError("provider payload has no images")
    hash_matches = prev_sync.get("last_content_hash") == content_hash(_hashable_norm(norm))
    # Artwork we failed to fetch last time (or never fetched) keeps the product out of the
    # "unchanged" shortcut, so a later refresh retries it.
    artwork_pending = (
        fetch_artwork and not provider_deleted and bool(await pending_artwork(db, product, norm))
    )
    if (
        hash_matches
        and not artwork_pending
        and not (mirror_images and _unmirrored_count(product) > 0)
        and not _legacy_mirror_count(product)
    ):
        now = datetime.now(UTC).isoformat()
        meta = dict(product.metafields or {})
        meta["sync"] = {**prev_sync, "last_synced_at": now}
        product.metafields = meta
        below_cost = _below_cost_count(product)  # before save(): it expires relationships
        await catalog_repo.save(db, product)
        return {
            "unchanged": True,
            "variants_updated": 0,
            "variants_added": 0,
            "variants_retired": 0,
            "images_reconciled": 0,
            "below_cost": below_cost,
            "warnings": [],
            "print_files_wired": await wire_print_files(db, product),
        }
    manage_price = bool(prev_sync.get("manage_price", False))
    by_pid = _variant_by_provider_id(product)
    if not provider_deleted:
        # A deleted product must always be retirable, even if its payload is
        # degenerate; everything else is validated before the first write.
        _assert_importable(norm)
        new_skus = [
            v["sku"]
            for v in norm["variants"]
            if v["is_enabled"] and v["provider_variant_id"] not in by_pid
        ]
        taken = await catalog_repo.skus_exist(db, new_skus)
        if taken:
            raise SkuConflictError(min(taken))
    positions = [v.position for v in product.variants]
    next_position = (max(positions) + 1) if positions else 0
    updated = added = retired = 0
    seen: set[str] = set()
    for v in norm["variants"]:
        pid = v["provider_variant_id"]
        # Provider-deleted products sell nothing: every variant retires, without
        # touching the normalized plan (the content hash must stay comparable).
        if not v["is_enabled"] or provider_deleted:
            existing = by_pid.get(pid)
            if existing is not None and (existing.attributes or {}).get("provider_enabled", True):
                attrs = dict(existing.attributes or {})
                attrs["provider_enabled"] = False
                existing.attributes = attrs
                retired += 1
            continue
        seen.add(pid)
        existing = by_pid.get(pid)
        if existing is None:
            db.add(
                Variant(
                    product_id=product.id,
                    sku=v["sku"],
                    title=v["title"],
                    price_minor=v["price_minor"],
                    attributes={
                        "provider": "printify",
                        "provider_variant_id": pid,
                        "options": v["options"],
                        "grams": v["grams"],
                        "cost_minor": v["cost_minor"],
                        "provider_price_minor": v["price_minor"],
                        "express_eligible": v["express_eligible"],
                        "economy_eligible": v["economy_eligible"],
                        "colour_family": v["colour_family"],
                        "is_default": v["is_default"],
                        "provider_enabled": True,
                        "provider_available": v["is_available"],
                        "listed": True,
                    },
                    position=next_position,
                )
            )
            next_position += 1
            added += 1
            continue
        attrs = dict(existing.attributes or {})
        patch = {
            "provider_available": v["is_available"],
            "provider_enabled": True,
            "options": v["options"],
            "grams": v["grams"],
            "cost_minor": v["cost_minor"],
            "provider_price_minor": v["price_minor"],
            "express_eligible": v["express_eligible"],
            "economy_eligible": v["economy_eligible"],
            "colour_family": v["colour_family"],
            # Moves when the owner picks another primary variant at the supplier.
            "is_default": v["is_default"],
        }
        if manage_price:
            patch["price_minor"] = None  # marker: handled below, not stored
        # None marks the price only; a colour that has no family is stored as None.
        keep = {k: val for k, val in patch.items() if val is not None or k == "colour_family"}
        changed = any(attrs.get(k) != val for k, val in keep.items())
        title_changed = existing.title != v["title"]
        price_changed = manage_price and existing.price_minor != v["price_minor"]
        if changed or title_changed or price_changed:
            attrs.update(keep)
            existing.attributes = attrs
            if title_changed:
                existing.title = v["title"]
            if price_changed:
                existing.price_minor = v["price_minor"]
            updated += 1
    for pid, variant in by_pid.items():
        if pid not in seen and (variant.attributes or {}).get("provider_enabled", True):
            attrs = dict(variant.attributes or {})
            attrs["provider_enabled"] = False
            variant.attributes = attrs
            retired += 1
    # A tombstone carries no pictures: keep the last known gallery for a retired product.
    # If the supplier restores it, the next refresh reconciles normally.
    images_reconciled = (
        0
        if provider_deleted
        else await _reconcile_images(db, product, norm, mirror_images=mirror_images)
    )
    now = datetime.now(UTC).isoformat()
    meta = _metafields(norm, product.metafields, now)
    enabled = [] if provider_deleted else [v for v in norm["variants"] if v["is_enabled"]]
    sync = dict(meta.get("sync", {}) or {})
    sync.update(
        {
            "provider_enabled_count": len(enabled),
            "provider_available_count": sum(1 for v in enabled if v["is_available"]),
            "skipped_disabled": len(norm["variants"]) - len(enabled),
            "manage_price": manage_price,
            "provider_deleted": provider_deleted,
        }
    )
    meta["sync"] = sync
    product.metafields = meta
    # A hand-placed product stays where the owner put it.
    await category_service.assign_auto(db, product)
    await catalog_repo.save(db, product)
    await db.refresh(product, attribute_names=["variants", "images"])
    await _ensure_maps(db, product, norm)
    report = {
        "unchanged": False,
        "variants_updated": updated,
        "variants_added": added,
        "variants_retired": retired,
        "images_reconciled": images_reconciled,
        "below_cost": _below_cost_count(product),
        "warnings": [],
    }
    if fetch_artwork and not provider_deleted:
        report.update(await sync_artwork(db, product, norm))
        await db.refresh(product, attribute_names=["artwork_revisions"])
    report["print_files_wired"] = await wire_print_files(db, product)
    from domains.catalog import highlight_service

    # A sync can retire every variant (or the provider can delete the product): a highlighted
    # product that can no longer be bought comes off the highlights, with a warning.
    warning = await highlight_service.drop_unavailable(db, product, "content_sync")
    if warning:
        report["warnings"].append(warning)
    if product.status == ProductStatus.ACTIVE:
        from domains.catalog import service as catalog_service

        await catalog_service.enqueue_indexnow_submission(db, product)
    return report


def _drop_image(product: Product, row: ProductImage) -> None:
    """Remove a supplier row through the collection (delete-orphan).

    A row deleted with `db.delete()` can stay in `product.images` and make the product's
    next save cascade onto it and fail.
    """
    if row in product.images:
        product.images.remove(row)


async def _reconcile_images(
    db: AsyncSession, product: Product, norm: dict, *, mirror_images: bool = False
) -> int:
    """Reconcile the supplier's mockups with the product's picture rows.

    Identity is the mockup id stored in `alt`: one row per mockup. A refresh updates a
    row in place when its source changes, removes it when the supplier drops it, and
    collapses duplicates left by older syncs. Variant-linked rows and owner uploads are
    never touched. Old R2 objects are queued in this same transaction; the outbox deletes
    them after the commit, and only if no other row still references them.
    """
    picked = _pick_sync_images(norm["images"])
    wanted = {img["mockup_id"]: img for img in picked}
    meta = (product.metafields or {}).get("images_meta", {}) or {}
    managed = _supplier_rows(product, norm, set(wanted))

    # Older syncs re-inserted a mockup the payload introduced after the import. Keep one
    # row per mockup, preferring the one that already carries the current source.
    touched = 0
    by_mock: dict[str, ProductImage] = {}
    for row in managed:
        mock = row.provider_mockup_id or row.alt or ""
        kept = by_mock.get(mock)
        if kept is None:
            by_mock[mock] = row
            continue
        incoming = wanted.get(mock)
        if (
            incoming is not None
            and kept.source_url != incoming["src"]
            and row.source_url == incoming["src"]
        ):
            by_mock[mock] = row
            loser = kept
        else:
            loser = row
        await image_service.enqueue_cleanup(db, loser.id, image_service.asset_keys(loser))
        _drop_image(product, loser)
        touched += 1

    reset = False
    for position, img in enumerate(picked):
        mock = img["mockup_id"]
        linked = [str(i) for i in img["variant_ids"]]
        row = by_mock.get(mock)
        if row is None:
            url = img["src"]
            if mirror_images:
                try:
                    url = await _mirror_image(img["src"])
                except Exception:  # noqa: BLE001 — best-effort; source URL stays
                    url = img["src"]
            db.add(
                ProductImage(
                    product_id=product.id,
                    url=url,
                    source_url=img["src"],
                    provider_mockup_id=mock,
                    alt=_default_image_alt(product.title, img),
                    position=position,
                    provider_variant_ids=linked,
                )
            )
            touched += 1
            reset = True
            continue

        new_source = img["src"]
        changed = False
        legacy_mirror = row.source_url is None and image_service.is_mirrored_url(row.url)
        if row.source_url is None and row.url == new_source:
            # Legacy non-mirrored row: the source URL is already the picture. Backfill
            # the source (and mirror it if asked) without rebuilding the renditions.
            row.source_url = new_source
            changed = True
            if mirror_images:
                try:
                    mirrored = await _mirror_image(new_source)
                except Exception:  # noqa: BLE001 — best-effort, retry next refresh
                    mirrored = row.url
                if mirrored != row.url:
                    row.url = mirrored
        elif row.source_url != new_source:
            # The supplier's picture changed, or a legacy mirror has no known source.
            mirror_failed = False
            if mirror_images or legacy_mirror:
                try:
                    new_url = await _mirror_image(new_source)
                except Exception:  # noqa: BLE001 — best-effort; source URL stays
                    mirror_failed = legacy_mirror
                    new_url = row.url if legacy_mirror else new_source
            else:
                new_url = new_source
            if mirror_failed:
                # Keep the last working mirror and leave `source_url` unset so a later
                # refresh retries. Switching a working picture to an unreachable source
                # would be worse than a stale one.
                pass
            elif new_url == row.url:
                # The content-addressed mirror hit the same object: the bytes did not
                # change, so the existing renditions are still correct.
                row.source_url = new_source
                changed = True
            else:
                old_keys = image_service.asset_keys(row)
                new_key = r2.key_from_public_url(new_url)
                row.url = new_url
                row.source_url = new_source
                image_service.reset_renditions(row)
                await image_service.enqueue_cleanup(
                    db,
                    row.id,
                    old_keys,
                    keep={new_key} if new_key and new_key.startswith("printify/") else set(),
                )
                changed = True
                reset = True
        elif mirror_images and not image_service.is_mirrored_url(row.url):
            # The source did not move, but this row is not mirrored yet. The bytes are
            # identical, so copy it without rebuilding the renditions.
            try:
                mirrored = await _mirror_image(new_source)
            except Exception:  # noqa: BLE001 — best-effort, retry next refresh
                mirrored = row.url
            if mirrored != row.url:
                row.url = mirrored
                changed = True

        if row.provider_mockup_id != mock:
            row.provider_mockup_id = mock
            changed = True
        if not row.alt or row.alt == mock or is_supplier_mockup_id(row.alt, product):
            row.alt = _default_image_alt(product.title, img)
            changed = True
        if row.position != position:
            row.position = position
            changed = True
        if list(row.provider_variant_ids or []) != linked:
            row.provider_variant_ids = linked
            changed = True
        if changed:
            touched += 1

    for mock, row in list(by_mock.items()):
        if mock not in wanted:
            await image_service.enqueue_cleanup(db, row.id, image_service.asset_keys(row))
            _drop_image(product, row)
            touched += 1

    if touched:
        await db.flush()
    if reset:
        await image_service.kick(db)

    mirrored_rows = (
        await db.execute(
            select(ProductImage.provider_mockup_id, ProductImage.alt, ProductImage.url).where(
                ProductImage.product_id == product.id,
                ProductImage.variant_id.is_(None),
            )
        )
    ).all()
    mirrored_ids = sorted(
        (mock_id or alt)
        for mock_id, alt, url in mirrored_rows
        if ((mock_id or alt) or "") in wanted and image_service.is_mirrored_url(url)
    )
    stash = dict(meta)
    stash.update(
        {
            "total": len(norm["images"]),
            "imported": len(picked),
            "imported_ids": [img["mockup_id"] for img in picked],
            "mirrored": len(mirrored_ids),
            "mirrored_ids": mirrored_ids,
        }
    )
    full = dict(product.metafields or {})
    full["images_meta"] = stash
    product.metafields = full
    return touched


async def apply_availability_sync(db: AsyncSession, product: Product, raw: dict) -> dict:
    """Availability sync: variant flags + inventory levels ONLY. No content,
    image, price, or merchandising writes. Returns a report dict."""
    from domains.inventory import service as inventory_service
    from domains.inventory.schemas import LevelSnapshot

    await inventory_service.ensure_locations(db)
    norm = normalize_product(raw, None)
    # A provider-deleted product has nothing live: every variant reads as gone.
    live = {} if norm["is_deleted"] else {v["provider_variant_id"]: v for v in norm["variants"]}
    by_pid = _variant_by_provider_id(product)
    flags_changed = 0
    restocked: list[UUID] = []
    snapshot: list[LevelSnapshot] = []
    for pid, variant in by_pid.items():
        v = live.get(pid)
        enabled = bool(v and v["is_enabled"])
        available = bool(v and v["is_available"])
        attrs = dict(variant.attributes or {})
        # Back in stock: it could not be bought and now can. A variant never synced before has no
        # flags, so it reads as buyable and a first sync never counts as a restock.
        if (
            not (attrs.get("provider_enabled", True) and attrs.get("provider_available", True))
            and enabled
            and available
        ):
            restocked.append(variant.id)
        if (
            attrs.get("provider_enabled", True) != enabled
            or attrs.get("provider_available") != available
        ):
            attrs["provider_enabled"] = enabled
            attrs["provider_available"] = available
            variant.attributes = attrs
            flags_changed += 1
        # Every mapped SKU is written, including ones that just went dark: a stale
        # level would keep telling provider selection that stock exists.
        if variant.sku:
            snapshot.append(
                LevelSnapshot(
                    sku=variant.sku,
                    quantity=POD_AVAILABLE_QTY if enabled and available else 0,
                )
            )
    if flags_changed:
        await catalog_repo.save(db, product)
    if restocked:
        # Saved copies of these variants are noted for the weekly wishlist email.
        from domains.wishlist import repository as wishlist_repository

        await wishlist_repository.mark_restocked(db, restocked, datetime.now(UTC))
    levels_written = (
        await inventory_service.sync_levels(db, "printify", snapshot) if snapshot else 0
    )
    now = datetime.now(UTC).isoformat()
    meta = dict(product.metafields or {})
    sync = dict(meta.get("sync", {}) or {})
    sync.update(
        {
            "availability_checked_at": now,
            "availability_flags_changed": flags_changed,
            "availability_levels_written": levels_written,
        }
    )
    meta["sync"] = sync
    product.metafields = meta
    await catalog_repo.save(db, product)
    from domains.catalog import highlight_service

    warning = await highlight_service.drop_unavailable(db, product, "availability_sync")
    return {
        "flags_changed": flags_changed,
        "levels_written": levels_written,
        "levels": len(snapshot),
        "warnings": [warning] if warning else [],
    }
