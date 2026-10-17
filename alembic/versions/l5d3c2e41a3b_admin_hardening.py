"""admin_hardening

Admin backup codes and the known-device fingerprints behind new-device alerts.

Revision ID: l5d3c2e41a3b
Revises: l5d3c2e41a0b
Create Date: 2026-10-19 10:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'l5d3c2e41a3b'
down_revision: str | Sequence[str] | None = 'l5d3c2e41a0b'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('admins', sa.Column('known_devices', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False))
    op.create_table('admin_backup_codes',
        sa.Column('admin_id', sa.Uuid(), nullable=False),
        sa.Column('code_hash', sa.String(length=64), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['admin_id'], ['admins.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code_hash'),
    )
    op.create_index(op.f('ix_admin_backup_codes_admin_id'), 'admin_backup_codes', ['admin_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_admin_backup_codes_admin_id'), table_name='admin_backup_codes')
    op.drop_table('admin_backup_codes')
    op.drop_column('admins', 'known_devices')
