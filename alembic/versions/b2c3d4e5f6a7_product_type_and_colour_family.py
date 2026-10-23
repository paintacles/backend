"""product_type_and_colour_family

Products get a type (hoodies, mugs, ...) read from the supplier blueprint's title, and whether
the owner overrode it. The type itself is filled by the next sync, which is the only thing that
can read the blueprint; until then it is null and the product shows under every type.

Option names and colour families are backfilled here from data already stored, so filters and
smart-collection rules keep matching from the moment this runs rather than after a resync:
"Colors"/"Colour" become "Color" and "Sizes" becomes "Size" on every product and variant, and
each variant gets the `colour_family` of its Color value's hex code.

Downgrade drops the columns. It leaves the renamed options and the colour families in place:
the older code reads both spellings the same way (exact names it never filtered on) and ignores
the extra key.

Revision ID: b2c3d4e5f6a7
Revises: a1c2e3g4i5k6
Create Date: 2026-10-23 06:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from domains.catalog.product_types import canonical_option_name
from shared.colour_family import colour_family


revision: str = "b2c3d4e5f6a7"
down_revision: str | Sequence[str] | None = "a1c2e3g4i5k6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_products = sa.table(
    "products",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("metafields", postgresql.JSONB),
)
_variants = sa.table(
    "variants",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("product_id", postgresql.UUID(as_uuid=True)),
    sa.column("attributes", postgresql.JSONB),
)


def upgrade() -> None:
    op.add_column("products", sa.Column("product_type", sa.String(length=32), nullable=True))
    op.add_column(
        "products",
        sa.Column(
            "product_type_source", sa.String(length=8), nullable=False, server_default="auto"
        ),
    )
    op.create_index(
        "ix_products_status_product_type", "products", ["status", "product_type"], unique=False
    )
    _backfill_options()


def _backfill_options() -> None:
    conn = op.get_bind()
    hex_by_product: dict = {}
    # The product's own renames (old name -> new), so a variant's keys follow exactly what its
    # product's options became, including a colour option whose name never says "colour".
    names_by_product: dict = {}
    for product_id, meta in conn.execute(sa.select(_products.c.id, _products.c.metafields)):
        if not isinstance(meta, dict) or not isinstance(meta.get("options"), list):
            continue
        changed = False
        hexes: dict[str, str] = {}
        names: dict[str, str] = {}
        options = []
        for option in meta["options"]:
            if not isinstance(option, dict):
                options.append(option)
                continue
            name = canonical_option_name(option.get("name"), option.get("type"))
            names[str(option.get("name", ""))] = name
            if name != option.get("name"):
                changed = True
            if name == "Color":
                for value in option.get("values", []) or []:
                    if isinstance(value, dict) and value.get("hex"):
                        hexes[str(value.get("title", ""))] = str(value["hex"])
            options.append({**option, "name": name})
        hex_by_product[product_id] = hexes
        names_by_product[product_id] = names
        if changed:
            conn.execute(
                _products.update()
                .where(_products.c.id == product_id)
                .values(metafields={**meta, "options": options})
            )
    rows = conn.execute(sa.select(_variants.c.id, _variants.c.product_id, _variants.c.attributes))
    for variant_id, product_id, attrs in rows:
        if not isinstance(attrs, dict) or not isinstance(attrs.get("options"), dict):
            continue
        names = names_by_product.get(product_id, {})
        renamed = {names.get(k) or canonical_option_name(k): v for k, v in attrs["options"].items()}
        colour = renamed.get("Color")
        family = (
            colour_family(hex_by_product.get(product_id, {}).get(str(colour))) if colour else None
        )
        if renamed == attrs["options"] and attrs.get("colour_family") == family:
            continue
        conn.execute(
            _variants.update()
            .where(_variants.c.id == variant_id)
            .values(attributes={**attrs, "options": renamed, "colour_family": family})
        )


def downgrade() -> None:
    op.drop_index("ix_products_status_product_type", table_name="products")
    op.drop_column("products", "product_type_source")
    op.drop_column("products", "product_type")
