"""image_source_url

Product image rows remember the supplier URL they were last synced from. `url` may be
our R2 mirror, so a refresh could not otherwise tell that a mockup changed. Existing
rows are left NULL: the first content refresh after the release backfills them.

Revision ID: f0a1b2c3d4e5
Revises: e8c1a4b7d9f2
Create Date: 2026-10-25 12:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "f0a1b2c3d4e5"
down_revision: str | Sequence[str] | None = "e8c1a4b7d9f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("product_images", sa.Column("source_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("product_images", "source_url")
