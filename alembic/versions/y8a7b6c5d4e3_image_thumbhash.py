"""image_thumbhash

A ThumbHash preview for product images and collection pictures. Pictures that are already
resized go back to pending so the sweep fills the preview in (their resized copies keep
being served meanwhile).

Revision ID: y8a7b6c5d4e3
Revises: 59eb7df88dd3
Create Date: 2026-10-21 10:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'y8a7b6c5d4e3'
down_revision: str | Sequence[str] | None = '59eb7df88dd3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ('product_images', 'collection_images')


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column('thumbhash', sa.String(length=64), nullable=True))
        op.execute(
            f"UPDATE {table} SET rendition_status = 'pending', rendition_attempts = 0 "
            "WHERE rendition_status = 'ready' AND thumbhash IS NULL"
        )


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, 'thumbhash')
