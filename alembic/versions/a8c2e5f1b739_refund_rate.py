"""refund rate: sold and refunded units per product, the refund bookmark, a held-back flag

Revision ID: a8c2e5f1b739
Revises: f3a7c1d9e508
Create Date: 2026-10-18 18:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'a8c2e5f1b739'
down_revision: str | Sequence[str] | None = 'f3a7c1d9e508'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('product_stats', sa.Column('units_w', sa.Float(), server_default='0', nullable=False))
    op.add_column('product_stats', sa.Column('refund_w', sa.Float(), server_default='0', nullable=False))
    op.add_column('product_stats', sa.Column('held_back', sa.Boolean(), server_default=sa.false(), nullable=False))
    # Sales counted before this revision have no unit count; one unit per order is close
    # (orders_w fades at the same speed and is as of the same day), and better than zero,
    # which would make every old refund look like a rate over 100%.
    op.execute("UPDATE product_stats SET units_w = orders_w")
    op.add_column('recommendation_state', sa.Column('refund_cursor_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('recommendation_state', sa.Column('refund_cursor_id', sa.Uuid(), nullable=True))
    op.add_column('recommendation_state', sa.Column('refund_prior', sa.Float(), server_default='0', nullable=False))
    op.add_column('recommendation_state', sa.Column('refund_swept_on', sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column('recommendation_state', 'refund_swept_on')
    op.drop_column('recommendation_state', 'refund_prior')
    op.drop_column('recommendation_state', 'refund_cursor_id')
    op.drop_column('recommendation_state', 'refund_cursor_at')
    op.drop_column('product_stats', 'held_back')
    op.drop_column('product_stats', 'refund_w')
    op.drop_column('product_stats', 'units_w')
