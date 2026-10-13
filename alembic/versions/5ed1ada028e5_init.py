"""init

Revision ID: 5ed1ada028e5
Revises: 
Create Date: 2026-10-13 19:01:43.284675

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '5ed1ada028e5'
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
