"""categories

Product types stop being a list in code and become categories the owner manages: a name, a
slug, the words that put a product there, an order, a visible switch, and a banner and card
picture, plus the same two pictures for the "all categories" page. One category, "Others", is
the fallback that holds what no other category claims. It is never shown to customers and
cannot be deleted.

The seven types the code knew become the first categories, with the words their patterns
matched, and every product is moved into the category its type named. A product that had no
type yet (never synced since types arrived) is read from the blueprint title the same way the
old code read it. Products of type `other`, and those nothing matches, go to "Others".
`products.product_type` and `product_type_source` are replaced by `category_id` and
`category_source`.

Downgrade restores the two columns from the category slugs and drops the new tables. Categories
the owner added have no old type and become `other`.

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-10-24 12:00:00.000000

"""

import re
import uuid
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from shared.handles import new_uid


revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FALLBACK_POSITION = 1_000_000

# (old type value, name, slug, words, size label), in the order the old patterns were tried:
# the first match won, so the order carries meaning and becomes the categories' order.
SEED = (
    ("hoodies", "Hoodies", "hoodies", ["hood", "hooded", "hoodie"], "Size"),
    ("sweatshirts", "Sweatshirts", "sweatshirts", ["sweatshirt", "crewneck"], "Size"),
    ("t_shirts", "T-Shirts", "t-shirts", ["tshirt", "tee"], "Size"),
    ("mugs", "Mugs", "mugs", ["mug", "tumbler"], "Capacity"),
    ("blankets", "Blankets", "blankets", ["blanket"], "Size"),
    ("wall_art", "Wall Art", "wall-art", ["poster", "canvas", "print", "framed"], "Size"),
    ("ornaments", "Ornaments", "ornaments", ["ornament"], "Size"),
)

# A snapshot of the patterns the old code read blueprint titles with (they are gone from the
# code), used once to place products that had no type stored yet.
_OLD_RULES = (
    (re.compile(r"\bhood"), "hoodies"),
    (re.compile(r"\bsweatshirt|\bcrew\s?neck"), "sweatshirts"),
    (re.compile(r"\bt-?shirts?\b|\btees?\b"), "t_shirts"),
    (re.compile(r"\bmugs?\b|\btumblers?\b"), "mugs"),
    (re.compile(r"\bblankets?\b"), "blankets"),
    (re.compile(r"\bposters?\b|\bcanvas\b|\bprints?\b|\bframed\b"), "wall_art"),
    (re.compile(r"\bornaments?\b"), "ornaments"),
)

_categories = sa.table(
    "categories",
    sa.column("id", sa.Uuid()),
    sa.column("slug", sa.String),
    sa.column("uid", sa.String),
    sa.column("name", sa.String),
    sa.column("words", postgresql.JSONB),
    sa.column("position", sa.Integer),
    sa.column("visible", sa.Boolean),
    sa.column("is_fallback", sa.Boolean),
    sa.column("size_label", sa.String),
)
_products = sa.table(
    "products",
    sa.column("id", sa.Uuid()),
    sa.column("metafields", postgresql.JSONB),
    sa.column("product_type", sa.String),
    sa.column("product_type_source", sa.String),
    sa.column("category_id", sa.Uuid()),
    sa.column("category_source", sa.String),
)


def _picture_columns() -> list[sa.Column]:
    return [
        sa.Column("slot", sa.String(length=16), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("alt", sa.String(length=255), nullable=False),
        sa.Column("width_px", sa.Integer(), nullable=True),
        sa.Column("height_px", sa.Integer(), nullable=True),
        sa.Column(
            "renditions", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column("thumbhash", sa.String(length=64), nullable=True),
        sa.Column(
            "rendition_status", sa.String(length=16), server_default="pending", nullable=False
        ),
        sa.Column("rendition_error", sa.String(length=64), nullable=True),
        sa.Column("rendition_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=255), nullable=False),
        sa.Column("uid", sa.String(length=8), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("words", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("visible", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("is_fallback", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("size_label", sa.String(length=32), server_default="Size", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("NOT (is_fallback AND visible)", name=op.f("ck_categories_fallback_is_private")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categories")),
        sa.UniqueConstraint("uid", name=op.f("uq_categories_uid")),
    )
    op.create_index("ix_categories_position", "categories", ["position"])
    op.create_index(
        "uq_categories_one_fallback",
        "categories",
        ["is_fallback"],
        unique=True,
        postgresql_where=sa.text("is_fallback"),
    )

    op.create_table(
        "category_images",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        *_picture_columns(),
        sa.CheckConstraint("slot IN ('banner', 'card')", name=op.f("ck_category_images_slot")),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["categories.id"],
            name=op.f("fk_category_images_category_id_categories"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_category_images")),
        sa.UniqueConstraint("category_id", "slot", name="uq_category_images_slot"),
    )
    op.create_index(op.f("ix_category_images_category_id"), "category_images", ["category_id"])
    op.create_index(
        op.f("ix_category_images_rendition_status"), "category_images", ["rendition_status"]
    )

    op.create_table(
        "category_page_images",
        sa.Column("id", sa.Uuid(), nullable=False),
        *_picture_columns(),
        sa.CheckConstraint("slot IN ('banner', 'card')", name=op.f("ck_category_page_images_slot")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_category_page_images")),
        sa.UniqueConstraint("slot", name="uq_category_page_images_slot"),
    )
    op.create_index(
        op.f("ix_category_page_images_rendition_status"),
        "category_page_images",
        ["rendition_status"],
    )

    op.add_column("products", sa.Column("category_id", sa.Uuid(), nullable=True))
    op.add_column(
        "products",
        sa.Column("category_source", sa.String(length=8), server_default="auto", nullable=False),
    )
    op.create_foreign_key(
        op.f("fk_products_category_id_categories"),
        "products",
        "categories",
        ["category_id"],
        ["id"],
        ondelete="SET NULL",
    )

    ids = _seed_categories()
    _backfill_products(ids)

    op.drop_index("ix_products_status_product_type", table_name="products")
    op.drop_column("products", "product_type_source")
    op.drop_column("products", "product_type")
    op.create_index("ix_products_status_category_id", "products", ["status", "category_id"])


def _seed_categories() -> dict[str, uuid.UUID]:
    """The first categories, and "Others". Returns old type value -> category id (`other` is
    the fallback's)."""
    conn = op.get_bind()
    ids: dict[str, uuid.UUID] = {}
    used: set[str] = set()

    def fresh_uid() -> str:
        while True:
            uid = new_uid()
            if uid not in used:
                used.add(uid)
                return uid

    rows = []
    for position, (old, name, slug, words, size_label) in enumerate(SEED):
        ids[old] = uuid.uuid4()
        rows.append(
            {
                "id": ids[old],
                "slug": slug,
                "uid": fresh_uid(),
                "name": name,
                "words": words,
                "position": position,
                "visible": True,
                "is_fallback": False,
                "size_label": size_label,
            }
        )
    ids["other"] = uuid.uuid4()
    rows.append(
        {
            "id": ids["other"],
            "slug": "others",
            "uid": fresh_uid(),
            "name": "Others",
            "words": [],
            "position": FALLBACK_POSITION,
            "visible": False,
            "is_fallback": True,
            "size_label": "Size",
        }
    )
    conn.execute(sa.insert(_categories), rows)
    return ids


def _old_type_of(meta: object) -> str:
    provider = meta.get("provider") if isinstance(meta, dict) else None
    title = provider.get("blueprint_title") if isinstance(provider, dict) else None
    if isinstance(title, str) and title.strip():
        words = title.lower()
        for pattern, old in _OLD_RULES:
            if pattern.search(words):
                return old
    return "other"


def _backfill_products(ids: dict[str, uuid.UUID]) -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.select(
            _products.c.id,
            _products.c.metafields,
            _products.c.product_type,
            _products.c.product_type_source,
        )
    ).all()
    for product_id, meta, product_type, source in rows:
        old = product_type if product_type in ids else _old_type_of(meta)
        conn.execute(
            _products.update()
            .where(_products.c.id == product_id)
            .values(
                category_id=ids[old],
                category_source="manual" if source == "manual" else "auto",
            )
        )


def downgrade() -> None:
    op.add_column("products", sa.Column("product_type", sa.String(length=32), nullable=True))
    op.add_column(
        "products",
        sa.Column("product_type_source", sa.String(length=8), server_default="auto", nullable=False),
    )
    conn = op.get_bind()
    by_slug = {slug: old for old, _name, slug, _words, _size in SEED}
    categories = {
        row.id: row
        for row in conn.execute(
            sa.select(_categories.c.id, _categories.c.slug, _categories.c.is_fallback)
        )
    }
    for product_id, category_id, source in conn.execute(
        sa.select(_products.c.id, _products.c.category_id, _products.c.category_source)
    ).all():
        category = categories.get(category_id)
        old = None if category is None else by_slug.get(category.slug, "other")
        conn.execute(
            _products.update()
            .where(_products.c.id == product_id)
            .values(
                product_type=old,
                product_type_source="manual" if source == "manual" else "auto",
            )
        )
    op.create_index(
        "ix_products_status_product_type", "products", ["status", "product_type"], unique=False
    )
    op.drop_index("ix_products_status_category_id", table_name="products")
    op.drop_constraint(op.f("fk_products_category_id_categories"), "products", type_="foreignkey")
    op.drop_column("products", "category_source")
    op.drop_column("products", "category_id")
    op.drop_index(op.f("ix_category_page_images_rendition_status"), table_name="category_page_images")
    op.drop_table("category_page_images")
    op.drop_index(op.f("ix_category_images_rendition_status"), table_name="category_images")
    op.drop_index(op.f("ix_category_images_category_id"), table_name="category_images")
    op.drop_table("category_images")
    op.drop_index("uq_categories_one_fallback", table_name="categories")
    op.drop_index("ix_categories_position", table_name="categories")
    op.drop_table("categories")
