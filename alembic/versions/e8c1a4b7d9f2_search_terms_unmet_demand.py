"""search terms: count close-match and sold-out searches

Revision ID: e8c1a4b7d9f2
Revises: c3d4e5f6a7b8
Create Date: 2026-10-24 21:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'e8c1a4b7d9f2'
down_revision: str | Sequence[str] | None = 'c3d4e5f6a7b8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The default fills the rows already there with 0, so the columns can be NOT NULL at once.
    # Old days stay at 0: they were counted before these two outcomes were told apart.
    op.add_column('search_terms', sa.Column('near_misses', sa.Integer(), server_default='0', nullable=False))
    op.add_column('search_terms', sa.Column('unavailable', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('search_terms', 'unavailable')
    op.drop_column('search_terms', 'near_misses')
