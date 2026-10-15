"""artwork_storage_key_index

Artwork rows are per-owner revisions; the stored object is content-addressed and
shared. The global unique constraint on storage_key forced "one row per byte
content", which attached a second variant's upload to the first variant's row and
made reverting to an older file impossible. It becomes a plain index.

Downgrade restores the unique constraint and fails if two rows already share a key
(that is the data this revision exists to allow).

Revision ID: c3d91a7e5b42
Revises: 038363437b0f
Create Date: 2026-10-15 18:00:00.000000

"""
from collections.abc import Sequence

from alembic import op


revision: str = 'c3d91a7e5b42'
down_revision: str | Sequence[str] | None = '038363437b0f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f('uq_artwork_assets_storage_key'), 'artwork_assets', type_='unique')
    op.create_index(
        op.f('ix_artwork_assets_storage_key'), 'artwork_assets', ['storage_key'], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_artwork_assets_storage_key'), table_name='artwork_assets')
    op.create_unique_constraint(
        op.f('uq_artwork_assets_storage_key'), 'artwork_assets', ['storage_key']
    )
