"""image_provider_mockup_id

Product image rows remember the supplier mockup id independently from `alt`.
Decouples supplier identity from public SEO/accessibility alt text. Existing
synced rows are backfilled from `alt` where `source_url` is present.

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-11-05 20:45:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "b3c4d5e6f7a8"
down_revision: str | Sequence[str] | None = "a2b3c4d5e6f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "product_images",
        sa.Column("provider_mockup_id", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_product_images_provider_mockup_id",
        "product_images",
        ["provider_mockup_id"],
    )
    op.execute(
        sa.text(
            "UPDATE product_images "
            "SET provider_mockup_id = alt "
            "WHERE source_url IS NOT NULL AND alt IS NOT NULL AND provider_mockup_id IS NULL"
        )
    )


def downgrade() -> None:
    op.drop_index("ix_product_images_provider_mockup_id", table_name="product_images")
    op.drop_column("product_images", "provider_mockup_id")
