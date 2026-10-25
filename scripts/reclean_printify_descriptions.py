"""Re-clean product descriptions flattened by the old Printify importer.

The old importer collapsed every whitespace run, turning `<br/>` section breaks and
"- " bullets into one line. This rewrites only products whose stored description is
still exactly that legacy output from the provider's current description; an
owner-edited description is never touched. Dry run by default.

Usage (Printify and database credentials as for the app; a missing value is read from
the .env at the repository root, and a variable already in the environment wins — in
ENV=production the file is not read at all):

    .venv/bin/python scripts/reclean_printify_descriptions.py
        lists the products that would be repaired

    .venv/bin/python scripts/reclean_printify_descriptions.py --apply
        writes the repaired descriptions

    .venv/bin/python scripts/reclean_printify_descriptions.py --product-id <uuid> --apply
        repairs one product only
"""

import argparse
import asyncio
import os
import sys
from uuid import UUID

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.env_file import load_env_file

# Before the imports below: core.config reads the environment once, when it is imported.
load_env_file()

from sqlalchemy import select

from core.db import async_session_factory
from domains.catalog import printify_sync
from domains.catalog.models import Product
from domains.fulfillment.adapters import registry


async def run(args: argparse.Namespace) -> None:
    adapter = registry.get("printify")
    async with async_session_factory() as db:
        statement = (
            select(Product).where(Product.description.is_not(None)).order_by(Product.created_at)
        )
        if args.product_id:
            statement = statement.where(Product.id == args.product_id)
        products = (await db.execute(statement)).scalars().all()

        changed = unchanged = skipped = failed = 0
        for product in products:
            provider = (product.metafields or {}).get("provider", {}) or {}
            printify_product_id = provider.get("printify_product_id")
            if not printify_product_id:
                skipped += 1
                continue
            try:
                raw = await adapter.get_shop_product(printify_product_id=str(printify_product_id))
            except Exception as exc:  # noqa: BLE001 — one bad product must not stop the rest
                failed += 1
                print(f"FAILED  {product.slug}: {exc}")
                continue

            cleaned = printify_sync.recleaned_description(
                product.description, str(raw.get("description", "") or "")
            )
            if cleaned is None:
                unchanged += 1
                continue

            changed += 1
            print(f"{'UPDATED' if args.apply else 'WOULD UPDATE'}  {product.slug}")
            if args.apply:
                product.description = cleaned

        if args.apply:
            await db.commit()

        print(f"\nchanged={changed} unchanged={unchanged} not_linked={skipped} failed={failed}")
        if args.apply and changed:
            print("Product pages cached by the storefront need revalidation.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the repairs; without it the script only reports",
    )
    parser.add_argument("--product-id", type=UUID, help="repair one local product by id")
    try:
        asyncio.run(run(parser.parse_args()))
    except RuntimeError as exc:
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
