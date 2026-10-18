"""cart lines remember what the customer last saw (price, currency, availability)

Revision ID: r1d9c8ea7091
Revises: q0c8b7d96f80
Create Date: 2026-10-19 09:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'r1d9c8ea7091'
down_revision: str | Sequence[str] | None = 'q0c8b7d96f80'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('cart_items', sa.Column('seen_unit_minor', sa.Integer(), nullable=True))
    op.add_column('cart_items', sa.Column('seen_currency', sa.String(length=3), nullable=True))
    op.add_column(
        'cart_items',
        sa.Column('seen_available', sa.Boolean(), server_default='true', nullable=False),
    )
    # Carts that are not converted keep working: a line with no baseline gets one the first
    # time the customer adds to or acknowledges the cart, and shows no change until then.


def downgrade() -> None:
    op.drop_column('cart_items', 'seen_available')
    op.drop_column('cart_items', 'seen_currency')
    op.drop_column('cart_items', 'seen_unit_minor')
