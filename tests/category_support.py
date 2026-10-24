"""Seed helpers for the category tests: categories and placements are inserted directly (no HTTP)
so a test can set exactly the words, order and visibility it cares about."""

from domains.catalog import category_repository as repo
from domains.catalog import category_service, repository
from domains.catalog.models import Category, Product

P = "/api/v1/catalog"


async def make_category(
    db, name, words=(), *, visible=True, position=None, slug=None, size_label="Size"
) -> Category:
    await category_service.ensure_fallback(db)
    made = Category(
        slug=slug or category_service.slug_from(name),
        uid=await repository.free_uid(db, Category),
        name=name,
        words=category_service.normalize_words(words),
        position=await repo.next_position(db) if position is None else position,
        visible=visible,
        size_label=size_label,
    )
    db.add(made)
    await db.flush()
    await db.refresh(made)
    return made


async def place(db, product: Product, category: Category, *, source="auto") -> Product:
    """Put a product in a category directly (no matching)."""
    product.category = category
    product.category_id = category.id
    product.category_source = source
    await db.flush()
    return product


def blueprint(title: str, **extra) -> dict:
    """Product metafields as a sync leaves them: the supplier's blueprint title and tags."""
    return {"provider": {"blueprint_title": title}, **extra}
