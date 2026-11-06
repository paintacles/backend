"""Backfill SEO alt text and provider_mockup_id for existing catalog images.

Before commit 13cecbf, Printify sync stored supplier mockup ids directly in
`ProductImage.alt`. Migration b3c4d5e6f7a8 added `provider_mockup_id` but left
existing `alt` text untouched (and skipped legacy rows where `source_url` was NULL).

This script:
1. Populates `provider_mockup_id` from `alt` where it is still NULL.
2. Replaces internal supplier mockup ids in `alt` with descriptive, customer-friendly
   SEO copy (e.g. '{Product Title} - Front View | Paintacles').
3. Preserves custom, admin-curated alt text untouched.

Dry run by default.

Usage:
    .venv/bin/python scripts/backfill_product_image_alts.py
        lists the products and images that would be updated

    .venv/bin/python scripts/backfill_product_image_alts.py --apply
        writes the updated provider_mockup_id and alt text to the database

    .venv/bin/python scripts/backfill_product_image_alts.py --product-id <uuid> --apply
        updates images for a single product only
"""

import argparse
import asyncio
import os
import sys
from uuid import UUID

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.env_file import load_env_file

load_env_file()

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from core.db import async_session_factory
from domains.catalog import printify_sync
from domains.catalog.models import Product


async def backfill_images(
    db: AsyncSession,
    *,
    product_id: UUID | None = None,
    apply: bool = False,
    verbose: bool = False,
) -> dict[str, int]:
    stmt = select(Product).options(selectinload(Product.images)).order_by(Product.created_at)
    if product_id:
        stmt = stmt.where(Product.id == product_id)

    products = (await db.execute(stmt)).scalars().all()

    total_products = len(products)
    products_modified = 0
    total_images = 0
    images_mockup_backfilled = 0
    images_alt_backfilled = 0

    for product in products:
        product_changed = False
        for image in product.images:
            total_images += 1
            orig_mockup_id = image.provider_mockup_id
            orig_alt = image.alt
            image_changed = False

            # 1. Backfill provider_mockup_id if missing
            if not image.provider_mockup_id:
                if printify_sync.is_supplier_mockup_id(image.alt, product):
                    image.provider_mockup_id = image.alt
                    image_changed = True
                    images_mockup_backfilled += 1
                else:
                    meta = (product.metafields or {}).get("images_meta", {}) or {}
                    imported_ids = meta.get("imported_ids", [])
                    if image.position < len(imported_ids):
                        image.provider_mockup_id = imported_ids[image.position]
                        image_changed = True
                        images_mockup_backfilled += 1

            # 2. Backfill alt with SEO description if missing or holding raw supplier id
            is_raw_mockup = printify_sync.is_supplier_mockup_id(image.alt, product) or (
                image.provider_mockup_id and image.alt == image.provider_mockup_id
            )
            if not image.alt or is_raw_mockup:
                new_alt = printify_sync.alt_from_mockup_or_position(
                    product.title,
                    mockup_id=image.provider_mockup_id,
                    source_url=image.source_url,
                    position=image.position,
                )
                if new_alt != image.alt:
                    image.alt = new_alt
                    image_changed = True
                    images_alt_backfilled += 1

            if image_changed:
                product_changed = True
                if verbose or not apply:
                    print(
                        f"  [image {image.id}] pos={image.position}\n"
                        f"    mockup_id: {orig_mockup_id} -> {image.provider_mockup_id}\n"
                        f"    alt:       {orig_mockup_id or orig_alt} -> {image.alt}"
                    )

        if product_changed:
            products_modified += 1
            if apply:
                await db.flush()

    if apply:
        print("\nAPPLIED updates to database:")
    else:
        print("\nDRY RUN complete (no changes written). Run with --apply to commit:")

    print(f"  Products scanned:            {total_products}")
    print(f"  Products modified:           {products_modified}")
    print(f"  Images scanned:              {total_images}")
    print(f"  provider_mockup_id updated:  {images_mockup_backfilled}")
    print(f"  alt text updated to SEO:     {images_alt_backfilled}")

    return {
        "products_scanned": total_products,
        "products_modified": products_modified,
        "images_scanned": total_images,
        "mockup_ids_updated": images_mockup_backfilled,
        "alts_updated": images_alt_backfilled,
    }


async def run(args: argparse.Namespace, session: AsyncSession | None = None) -> dict[str, int]:
    if session is not None:
        return await backfill_images(
            session, product_id=args.product_id, apply=args.apply, verbose=args.verbose
        )
    async with async_session_factory() as db:
        res = await backfill_images(
            db, product_id=args.product_id, apply=args.apply, verbose=args.verbose
        )
        if args.apply:
            await db.commit()
        return res


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--apply", action="store_true", help="write changes to the database (commits transaction)"
    )
    parser.add_argument("--product-id", type=UUID, help="target a specific product UUID")
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="show details of all scanned images"
    )
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
