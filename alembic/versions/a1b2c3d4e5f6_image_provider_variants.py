"""image_provider_variants

The supplier variants each synced product image applies to, so the storefront can show a
colour's own pictures. Existing rows start empty (shared) until their product is refreshed.

Revision ID: a1b2c3d4e5f6
Revises: z9b8c7d6e5f4
Create Date: 2026-10-22 10:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'a1b2c3d4e5f6'
down_revision: str | Sequence[str] | None = 'z9b8c7d6e5f4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'product_images',
        sa.Column(
            'provider_variant_ids',
            postgresql.JSONB(astext_type=sa.Text()),
            server_default='[]',
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column('product_images', 'provider_variant_ids')
