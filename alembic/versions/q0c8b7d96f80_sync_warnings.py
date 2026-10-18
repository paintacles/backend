"""sync warnings: a read/unread log of things a provider sync did that an admin should see

Revision ID: q0c8b7d96f80
Revises: p9b7a6c85e7f
Create Date: 2026-10-18 20:20:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'q0c8b7d96f80'
down_revision: str | Sequence[str] | None = 'p9b7a6c85e7f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'sync_warnings',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('kind', sa.String(length=64), nullable=False),
        sa.Column('source', sa.String(length=64), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=True),
        sa.Column('product_title', sa.String(length=255), nullable=True),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('read_by', sa.String(length=255), nullable=True),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_sync_warnings_product_id_products'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_sync_warnings')),
    )
    op.create_index(op.f('ix_sync_warnings_kind'), 'sync_warnings', ['kind'])
    op.create_index('ix_sync_warnings_read_created', 'sync_warnings', ['read_at', 'created_at'])


def downgrade() -> None:
    op.drop_index('ix_sync_warnings_read_created', table_name='sync_warnings')
    op.drop_index(op.f('ix_sync_warnings_kind'), table_name='sync_warnings')
    op.drop_table('sync_warnings')
