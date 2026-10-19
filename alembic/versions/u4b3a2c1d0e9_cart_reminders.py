"""carts remember when their owner was last reminded about them

Revision ID: u4b3a2c1d0e9
Revises: t3f1e0a92b3c
Create Date: 2026-10-20 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'u4b3a2c1d0e9'
down_revision: str | Sequence[str] | None = 't3f1e0a92b3c'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('carts', sa.Column('reminded_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('carts', 'reminded_at')
