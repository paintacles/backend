"""image_renditions

Resized copies of product images: dimensions, the list of renditions and their build status.

Revision ID: k4c2b1d30f2a
Revises: j3b1a0c29e1f
Create Date: 2026-10-18 14:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'k4c2b1d30f2a'
down_revision: str | Sequence[str] | None = 'j3b1a0c29e1f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('product_images', sa.Column('width_px', sa.Integer(), nullable=True))
    op.add_column('product_images', sa.Column('height_px', sa.Integer(), nullable=True))
    op.add_column('product_images', sa.Column('renditions', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False))
    op.add_column('product_images', sa.Column('rendition_status', sa.String(length=16), server_default='pending', nullable=False))
    op.add_column('product_images', sa.Column('rendition_error', sa.String(length=64), nullable=True))
    op.add_column('product_images', sa.Column('rendition_attempts', sa.Integer(), server_default='0', nullable=False))
    op.create_index(op.f('ix_product_images_rendition_status'), 'product_images', ['rendition_status'])


def downgrade() -> None:
    op.drop_index(op.f('ix_product_images_rendition_status'), table_name='product_images')
    for column in ('rendition_attempts', 'rendition_error', 'rendition_status', 'renditions', 'height_px', 'width_px'):
        op.drop_column('product_images', column)
