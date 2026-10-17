"""upload grants: the print position a product file will fill

Revision ID: m6e4d3f52b4c
Revises: l5d3c2e41a3b
Create Date: 2026-10-17 15:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'm6e4d3f52b4c'
down_revision: str | Sequence[str] | None = 'l5d3c2e41a3b'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('upload_grants', sa.Column('placement', sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column('upload_grants', 'placement')
