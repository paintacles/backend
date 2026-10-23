"""order_gift

Gift details on the cart and the order: a flag, the card message, the recipient's name and
the recipient's email (encrypted, kept only until it has been used).

Revision ID: c7e1a9d3b5f2
Revises: a1b2c3d4e5f6
Create Date: 2026-10-22 11:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'c7e1a9d3b5f2'
down_revision: str | Sequence[str] | None = 'a1b2c3d4e5f6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ('carts', 'orders')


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


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, 'gift_recipient_email')
        op.drop_column(table, 'gift_recipient_name')
        op.drop_column(table, 'gift_message')
        op.drop_column(table, 'is_gift')
