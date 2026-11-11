"""Bring the category list to the agreed set, in the agreed order.

The set is the SPEC below: one entry per category, first to last. For each entry the script
makes the category if it does not exist, or brings an existing one (found by slug) to the same
name, slug, words and size label. Then it retires the categories in RETIRE, ranks everything in
SPEC order and places the automatically matched products again. It goes through the same service
functions as the admin routes (so the words are normalized and checked, products are matched
again, "Others" stays last) and writes an audit entry for every change.

It is safe to run twice: a second run finds nothing to change.

Usage (DATABASE_URL, SECRET_KEY and PII_ENCRYPTION_KEYS must be set, as for the app; missing ones
are read from the .env at the repository root, and a variable already in the environment wins):

    .venv/bin/python scripts/seed_categories.py
        dry run: does everything in one transaction, prints what would change and how many
        products each category would hold, then rolls the transaction back. Nothing is saved.

    .venv/bin/python scripts/seed_categories.py --apply
        the same, then saves it.

Things worth knowing before --apply:
- A category the script does not know (one made in the console) is kept and ranked after the
  SPEC, in its current order. The script never deletes anything except RETIRE.
- Hand-placed products are never moved, except those in a retired category: they are matched
  again, because the place the owner chose no longer exists.
- Customers only see a category once it holds a live product, so the new ones stay out of sight
  until products are published into them.
"""

import argparse
import asyncio
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.env_file import load_env_file

# Before the imports below: core.config reads the environment once, when it is imported.
load_env_file()

from core.db import async_session_factory
from domains.admin import audit
from domains.catalog import category_repository as repo
from domains.catalog import category_service
from domains.catalog.models import ProductStatus
from domains.catalog.schemas import CategoryCreate, CategoryUpdate

ACTOR = (None, "cli:seed_categories")


@dataclass(frozen=True)
class Spec:
    name: str
    slug: str
    words: tuple[str, ...]
    size_label: str = "Size"
    # The slug of an existing category this entry takes over (renaming it keeps its uid, so
    # every saved link and its products stay). Defaults to `slug`.
    adopts: str | None = None


# Rank is list order. Narrow categories come first and broad ones last, because where a product
# could be several the first wins: "Long Sleeve Tee" must meet Long Sleeves before T-Shirts, and
# anything tagged "canvas" must meet Bags before Wall Art. Words are single words; a plain plural
# matches by itself ("sock" also matches "socks").
SPEC: tuple[Spec, ...] = (
    Spec(
        "Sweatshirts & Hoodies",
        "sweatshirts-hoodies",
        ("sweatshirt", "crewneck", "hood", "hooded", "hoodie"),
        adopts="sweatshirts",
    ),
    Spec("Baby Clothing", "baby-clothing", ("infant", "onesie", "bodysuit", "romper", "toddler")),
    Spec("Tank Tops", "tank-tops", ("tank", "tanktop")),
    Spec("Long Sleeves", "long-sleeves", ("longsleeve",)),
    Spec("Skirts & Dresses", "skirts-dresses", ("skirt", "dress")),
    Spec("T-Shirts", "t-shirts", ("tshirt", "tee")),
    Spec("Socks", "socks", ("sock",)),
    Spec("Hats", "hats", ("hat", "cap", "beanie", "snapback", "visor")),
    Spec("Bags", "bags", ("tote", "bag", "backpack", "pouch")),
    Spec("Phone Cases", "phone-cases", ("phone", "iphone"), size_label="Model"),
    Spec("Keychains & Pins", "keychains-pins", ("keychain", "keyring", "pin", "patch")),
    Spec("Mugs", "mugs", ("mug", "tumbler"), size_label="Capacity"),
    Spec("Kitchen", "kitchen", ("apron", "kitchen", "coaster", "potholder")),
    Spec("Towels", "towels", ("towel",)),
    Spec("Pillows & Covers", "pillows-covers", ("pillow", "pillowcase", "cushion")),
    Spec("Blankets", "blankets", ("blanket",)),
    Spec(
        "Bedding & Textiles",
        "bedding-textiles",
        ("bedding", "duvet", "comforter", "quilt", "rug", "doormat"),
    ),
    Spec("Ornaments", "ornaments", ("ornament",)),
    Spec(
        "Stationery",
        "stationery",
        ("notebook", "journal", "postcard", "sticker", "magnet", "planner", "bookmark"),
    ),
    Spec("Wall Art", "wall-art", ("poster", "framed", "canvas")),
    Spec("Home Decor", "home-decor", ("decor",)),
)

# Merged into Sweatshirts & Hoodies. Retired only after the SPEC has been applied, so the
# products it holds find their new category from the hood words.
RETIRE: tuple[str, ...] = ("hoodies",)


async def _counts(db) -> tuple[dict, dict]:
    return await repo.product_counts(db, None), await repo.product_counts(db, ProductStatus.ACTIVE)


async def sync(db, specs: tuple[Spec, ...], retire: tuple[str, ...], say: Callable[[str], None]):
    """Apply the spec inside the caller's transaction. Returns the ids in their final order."""
    existing = [c for c in await repo.list_categories(db) if not c.is_fallback]
    by_slug: dict = {}
    for category in existing:
        by_slug.setdefault(category.slug, category)  # the first in the owner's order, as the app
    ranked = []

    for spec in specs:
        words = list(spec.words)
        # The old slug first (the first run renames it), then the new one (every run after).
        current = (by_slug.get(spec.adopts) if spec.adopts else None) or by_slug.get(spec.slug)
        if current is None:
            made = await category_service.create_category(
                db,
                CategoryCreate(
                    name=spec.name, slug=spec.slug, words=words, size_label=spec.size_label
                ),
            )
            await audit.record(db, ACTOR, "category_created", "category", made.id, slug=made.slug)
            say(f"  + create   {spec.name}")
            ranked.append(made.id)
            continue
        changes: dict[str, object] = {}
        if current.name != spec.name:
            changes["name"] = spec.name
        if current.slug != spec.slug:
            changes["slug"] = spec.slug
        if list(current.words or []) != category_service.normalize_words(words):
            changes["words"] = words
        if current.size_label != spec.size_label:
            changes["size_label"] = spec.size_label
        if changes:
            await category_service.update_category(db, current.id, CategoryUpdate(**changes))
            await audit.record(
                db, ACTOR, "category_updated", "category", current.id, changed=sorted(changes)
            )
            say(f"  ~ update   {spec.name}  ({', '.join(sorted(changes))})")
        else:
            say(f"  = keep     {spec.name}")
        ranked.append(current.id)

    for slug in retire:
        old = by_slug.get(slug)
        if old is None or old.id in ranked:
            say(f"  - retire   {slug}: not there")
            continue
        _, held = await category_service.delete_category(db, old.id, confirm=True)
        await audit.record(
            db, ACTOR, "category_deleted", "category", old.id, slug=slug, products=held
        )
        say(f"  - retire   {old.name}  ({held} product(s) matched again)")

    retired = {by_slug[s].id for s in retire if s in by_slug}
    extras = [c for c in existing if c.id not in ranked and c.id not in retired]
    for category in extras:
        say(f"  ! kept     {category.name}: not in the list, ranked after it")
    await category_service.reorder_categories(db, ranked + [c.id for c in extras])
    return ranked + [c.id for c in extras]


async def report(db, before: tuple[dict, dict], known: set, say: Callable[[str], None]) -> None:
    """`known` is the ids of the categories that existed before the run."""
    all_before, _ = before
    all_now, live_now = await _counts(db)
    say("\nRank  Category                  Products (was)  Live   Words")
    for rank, category in enumerate(await repo.list_categories(db), start=1):
        was = all_before.get(category.id, 0) if category.id in known else "new"
        held = all_now.get(category.id, 0)
        shown = "-" if category.is_fallback else str(rank)
        say(
            f"{shown:<5} {category.name:<25} {held:>4} ({was:>3})"
            f"   {live_now.get(category.id, 0):>4}   {', '.join(category.words or [])}"
        )
    check = await category_service.reclassify_auto_products(db, dry_run=True)
    say(f"\nPlacement is stable: {check['moved']} product(s) would still move.")


def _where(db) -> str:
    url = db.bind.url
    return f"{url.host or 'local file'}/{url.database}"


async def run(*, apply: bool, say: Callable[[str], None] = print) -> None:
    async with async_session_factory() as db:
        say(f"Database: {_where(db)}  ({'APPLY' if apply else 'dry run'})\n")
        before = await _counts(db)
        known = {c.id for c in await repo.list_categories(db)}
        await sync(db, SPEC, RETIRE, say)
        await report(db, before, known, say)
        if apply:
            await db.commit()
            say("\nSaved.")
        else:
            await db.rollback()
            say("\nDry run: nothing was saved. Run again with --apply to save it.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Bring the categories to the agreed set.")
    parser.add_argument("--apply", action="store_true", help="save the changes (default: dry run)")
    args = parser.parse_args()
    asyncio.run(run(apply=args.apply))


if __name__ == "__main__":
    main()
