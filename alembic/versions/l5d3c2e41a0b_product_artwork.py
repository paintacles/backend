"""product artwork: placement and source on artwork_assets

Revision ID: l5d3c2e41a0b
Revises: k4c2b1d30f2a
Create Date: 2026-10-17 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'l5d3c2e41a0b'
down_revision: str | Sequence[str] | None = 'k4c2b1d30f2a'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('artwork_assets', sa.Column('placement', sa.String(length=32), nullable=True))
    op.add_column(
        'artwork_assets',
        sa.Column('source', sa.String(length=16), server_default='admin', nullable=False),
    )


def downgrade() -> None:
    op.drop_column('artwork_assets', 'source')
    op.drop_column('artwork_assets', 'placement')
