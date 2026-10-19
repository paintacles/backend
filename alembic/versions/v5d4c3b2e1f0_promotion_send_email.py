"""promotions: the announce flag is the admin's send_email tick

Revision ID: v5d4c3b2e1f0
Revises: u4b3a2c1d0e9
Create Date: 2026-10-21 10:00:00.000000

"""
from collections.abc import Sequence

from alembic import op

revision: str = 'v5d4c3b2e1f0'
down_revision: str | Sequence[str] | None = 'u4b3a2c1d0e9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column('promotions', 'announce', new_column_name='send_email')


def downgrade() -> None:
    op.alter_column('promotions', 'send_email', new_column_name='announce')
