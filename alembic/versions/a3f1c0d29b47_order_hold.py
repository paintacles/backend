"""order_hold

Production hold and cost snapshot:

- orders.fulfillment_release_at: when a paid order may go to print. NULL for orders paid
  before this revision, which therefore stay manual.
- order_items.cost_minor / cost_currency: provider cost frozen at sale.
- carts: one ACTIVE cart per customer. Existing duplicates are resolved first by marking
  every active cart except the newest ABANDONED (nothing is deleted).

Revision ID: a3f1c0d29b47
Revises: f7c2b9d41e68
Create Date: 2026-10-16 13:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'a3f1c0d29b47'
down_revision: str | Sequence[str] | None = 'f7c2b9d41e68'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('orders', sa.Column('fulfillment_release_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_orders_fulfillment_release_at', 'orders', ['fulfillment_release_at'])
    op.add_column('order_items', sa.Column('cost_minor', sa.Integer(), nullable=True))
    op.add_column('order_items', sa.Column('cost_currency', sa.String(length=3), nullable=True))
    op.execute(
        """
        UPDATE carts SET status = 'ABANDONED'
        WHERE status = 'ACTIVE' AND id NOT IN (
            SELECT DISTINCT ON (customer_id) id FROM carts
            WHERE status = 'ACTIVE' ORDER BY customer_id, created_at DESC, id DESC
        )
        """
    )
    op.create_index(
        'uq_cart_one_active_per_customer', 'carts', ['customer_id'], unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_index('uq_cart_one_active_per_customer', table_name='carts')
    op.drop_column('order_items', 'cost_currency')
    op.drop_column('order_items', 'cost_minor')
    op.drop_index('ix_orders_fulfillment_release_at', table_name='orders')
    op.drop_column('orders', 'fulfillment_release_at')
