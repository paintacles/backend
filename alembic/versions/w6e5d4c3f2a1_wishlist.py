"""wishlist: saved variants with a restock marker

Revision ID: w6e5d4c3f2a1
Revises: v5d4c3b2e1f0
Create Date: 2026-10-22 09:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'w6e5d4c3f2a1'
down_revision: str | Sequence[str] | None = 'v5d4c3b2e1f0'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('wishlist_items',
    sa.Column('customer_id', sa.Uuid(), nullable=False),
    sa.Column('variant_id', sa.Uuid(), nullable=False),
    sa.Column('restocked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('notified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_wishlist_items_customer_id_customers'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['variant_id'], ['variants.id'], name=op.f('fk_wishlist_items_variant_id_variants'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_wishlist_items')),
    sa.UniqueConstraint('customer_id', 'variant_id', name='uq_wishlist_customer_variant')
    )
    op.create_index(op.f('ix_wishlist_items_variant_id'), 'wishlist_items', ['variant_id'], unique=False)
    op.create_index('ix_wishlist_items_restocked', 'wishlist_items', ['restocked_at'], unique=False,
                    postgresql_where=sa.text('restocked_at IS NOT NULL'), sqlite_where=sa.text('restocked_at IS NOT NULL'))


def downgrade() -> None:
    op.drop_index('ix_wishlist_items_restocked', table_name='wishlist_items',
                  postgresql_where=sa.text('restocked_at IS NOT NULL'), sqlite_where=sa.text('restocked_at IS NOT NULL'))
    op.drop_index(op.f('ix_wishlist_items_variant_id'), table_name='wishlist_items')
    op.drop_table('wishlist_items')
