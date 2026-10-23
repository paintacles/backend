"""gift_recipient_records

An audit record of a gift recipient's email address once it leaves the order (encrypted, one
per order, deleted by the daily purge after GIFT_AUDIT_DAYS).

Revision ID: a1c2e3g4i5k6
Revises: c7e1a9d3b5f2
Create Date: 2026-10-22 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'a1c2e3g4i5k6'
down_revision: str | Sequence[str] | None = 'c7e1a9d3b5f2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'gift_recipient_records',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('order_id', sa.Uuid(), nullable=False),
        sa.Column('recipient_email', sa.Text(), nullable=False),
        sa.Column('reason', sa.String(length=32), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False
        ),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "reason IN ('sent', 'suppressed', 'cancelled', 'refunded', 'expired')",
            name=op.f('ck_gift_recipient_records_reason_known'),
        ),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('order_id'),
    )
    op.create_index(
        op.f('ix_gift_recipient_records_expires_at'), 'gift_recipient_records', ['expires_at']
    )


def downgrade() -> None:
    op.drop_index(
        op.f('ix_gift_recipient_records_expires_at'), table_name='gift_recipient_records'
    )
    op.drop_table('gift_recipient_records')
