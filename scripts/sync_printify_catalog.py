"""Discover and sync all products from Printify into the local catalog.

Use this after clearing the database, on initial setup, or to reconcile the local
catalog with the connected Printify shop.

Usage:
    uv run python scripts/sync_printify_catalog.py
        Discovers all products in Printify and imports missing ones immediately.

    uv run python scripts/sync_printify_catalog.py --dry-run
        Lists products found in Printify and reports what would be imported or refreshed
        without writing any changes to the database.

    uv run python scripts/sync_printify_catalog.py --queue
        Queues outbox tasks instead of importing inline (for background worker processing).

    uv run python scripts/sync_printify_catalog.py --mirror-images
        Copies mockups to R2 storage for imported items.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.env_file import load_env_file

load_env_file()

from sqlalchemy import select

from core.db import async_session_factory
from domains.admin import service as admin_service
from domains.catalog.models import Product
from domains.fulfillment.adapters import registry


async def _run_dry_run(*, refresh_existing: bool = False) -> None:
    adapter = registry.get("printify")
    async with async_session_factory() as db:
        rows = (await db.execute(select(Product.id, Product.metafields))).all()
        local_pids = {
            str(((m or {}).get("provider", {}) or {}).get("printify_product_id"))
            for _, m in rows
            if ((m or {}).get("provider", {}) or {}).get("printify_product_id")
        }

        print(
            f"Querying Printify shop catalog (mode: dry run, refresh existing: {refresh_existing})..."
        )
        discovered = 0
        to_import = []
        to_refresh = []

        async for item in adapter.iter_shop_products(limit=50):
            discovered += 1
            pid = str(item.get("id", ""))
            title = str(item.get("title", "Untitled"))
            if not pid:
                continue
            if pid in local_pids:
                to_refresh.append((pid, title))
            else:
                to_import.append((pid, title))

        print(f"\n[DRY RUN] Discovered {discovered} product(s) in Printify:")
        print(f"  - Missing from local DB (would import): {len(to_import)}")
        for pid, title in to_import:
            print(f"      • [{pid}] {title}")
        if refresh_existing:
            print(f"  - Already in local DB (would refresh):  {len(to_refresh)}")
        else:
            print(
                f"  - Already in local DB (would skip; pass --refresh-existing to refresh): {len(to_refresh)}"
            )
        for pid, title in to_refresh:
            print(f"      • [{pid}] {title}")
        print("\nNo database changes were made.")


async def _run_sync(
    sync_now: bool,
    mirror_images: bool,
    reason: str,
    *,
    refresh_existing: bool = False,
) -> None:
    async with async_session_factory() as db:
        print(
            f"Starting catalog discovery (mode: {'sync inline' if sync_now else 'queue outbox'}, refresh existing: {refresh_existing})..."
        )
        report = await admin_service.printify_discover(
            db,
            reason=reason,
            confirmed=True,
            actor="cli:sync_printify_catalog",
            mirror_images=mirror_images,
            sync_now=sync_now,
            refresh_existing=refresh_existing,
        )
        await db.commit()

        print("\nCatalog Discovery Complete:")
        print(f"  • Discovered at Printify: {report['discovered']}")
        if sync_now:
            print(f"  • Successfully imported: {report['imported']}")
            print(f"  • Successfully refreshed: {report['refreshed']}")
        else:
            print(f"  • Queued for import:    {report['imported_queued']}")
            print(f"  • Queued for refresh:   {report['refreshed_queued']}")
            print(f"  • Already queued:       {report['already_queued']}")
        if report.get("skipped_existing"):
            print(f"  • Skipped existing:     {report['skipped_existing']}")

        if report.get("failed"):
            print(f"\n[WARNING] {len(report['failed'])} product(s) failed:")
            for fail in report["failed"]:
                print(
                    f"  • [{fail.get('printify_product_id')}] {fail.get('action')}: {fail.get('error')}"
                )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Discover and import Printify shop catalog into the local Paintacles database."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect products in Printify and show what would be synced without saving changes.",
    )
    parser.add_argument(
        "--queue",
        action="store_true",
        help="Queue tasks in outbox rather than importing inline.",
    )
    parser.add_argument(
        "--mirror-images",
        action="store_true",
        help="Mirror product mockup images into R2 storage.",
    )
    parser.add_argument(
        "--refresh-existing",
        action="store_true",
        help="Also refresh products already present in the catalog.",
    )
    parser.add_argument(
        "--reason",
        default="CLI catalog discovery sync",
        help="Audit reason for the discovery sync (minimum 10 characters).",
    )

    args = parser.parse_args()

    if len(args.reason.strip()) < 10:
        print("Error: --reason must be at least 10 characters long.", file=sys.stderr)
        sys.exit(1)

    if args.dry_run:
        asyncio.run(_run_dry_run(refresh_existing=args.refresh_existing))
    else:
        sync_now = not args.queue
        asyncio.run(
            _run_sync(
                sync_now=sync_now,
                mirror_images=args.mirror_images,
                reason=args.reason,
                refresh_existing=args.refresh_existing,
            )
        )


if __name__ == "__main__":
    main()
