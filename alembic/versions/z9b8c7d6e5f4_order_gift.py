"""order_gift

Gift details on each cart line and order line (a flag, the card message, the recipient's name
and the recipient's email, encrypted and kept only until it has been used), plus a flag on the
order saying any line is a gift.

Revision ID: z9b8c7d6e5f4
Revises: y8a7b6c5d4e3
Create Date: 2026-10-21 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'z9b8c7d6e5f4'
down_revision: str | Sequence[str] | None = 'y8a7b6c5d4e3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ('cart_items', 'order_items')


def upgrade() -> None:
    for table in TABLES:
        op.add_column(
            table, sa.Column('is_gift', sa.Boolean(), server_default='false', nullable=False)
        )
        op.add_column(table, sa.Column('gift_message', sa.String(length=200), nullable=True))
        op.add_column(
            table, sa.Column('gift_recipient_name', sa.String(length=80), nullable=True)
        )
        op.add_column(table, sa.Column('gift_recipient_email', sa.Text(), nullable=True))
    op.add_column(
        'orders', sa.Column('is_gift', sa.Boolean(), server_default='false', nullable=False)
    )


def downgrade() -> None:
    op.drop_column('orders', 'is_gift')
    for table in TABLES:
        op.drop_column(table, 'gift_recipient_email')
        op.drop_column(table, 'gift_recipient_name')
        op.drop_column(table, 'gift_message')
        op.drop_column(table, 'is_gift')
