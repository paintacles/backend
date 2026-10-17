"""session_devices

What the signed-in device list shows: a device label, the last address and the last use.

Revision ID: i2a0f9b18d0e
Revises: h1f9e8a07cdf
Create Date: 2026-10-17 15:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'i2a0f9b18d0e'
down_revision: str | Sequence[str] | None = 'h1f9e8a07cdf'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('auth_sessions', sa.Column('device', sa.String(length=120), nullable=True))
    op.add_column('auth_sessions', sa.Column('ip_address', sa.String(length=64), nullable=True))
    op.add_column('auth_sessions', sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('auth_sessions', 'last_used_at')
    op.drop_column('auth_sessions', 'ip_address')
    op.drop_column('auth_sessions', 'device')
