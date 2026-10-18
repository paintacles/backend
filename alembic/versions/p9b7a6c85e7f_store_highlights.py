"""store highlights: up to 8 products an admin picked for the storefront

Revision ID: p9b7a6c85e7f
Revises: o8a6f5b74d6e
Create Date: 2026-10-18 20:10:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'p9b7a6c85e7f'
down_revision: str | Sequence[str] | None = 'o8a6f5b74d6e'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'store_highlights',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=False),
        sa.CheckConstraint('position >= 0 AND position < 8', name=op.f('ck_store_highlights_position')),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_store_highlights_product_id_products'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_store_highlights')),
        sa.UniqueConstraint('position', name=op.f('uq_store_highlights_position')),
        sa.UniqueConstraint('product_id', name=op.f('uq_store_highlights_product_id')),
    )


def downgrade() -> None:
    op.drop_table('store_highlights')
