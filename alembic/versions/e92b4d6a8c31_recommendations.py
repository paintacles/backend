"""recommendations: decaying counters, similar lists, trending bookmark, overrides

Revision ID: e92b4d6a8c31
Revises: d81a3c5e7f20
Create Date: 2026-10-18 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'e92b4d6a8c31'
down_revision: str | Sequence[str] | None = 'd81a3c5e7f20'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('product_stats',
    sa.Column('product_id', sa.Uuid(), nullable=False),
    sa.Column('orders_w', sa.Float(), nullable=False),
    sa.Column('trend_w', sa.Float(), nullable=False),
    sa.Column('views_w', sa.Float(), nullable=False),
    sa.Column('orders_count', sa.Integer(), nullable=False),
    sa.Column('as_of', sa.Date(), nullable=False),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_product_stats_product_id_products'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('product_id', name=op.f('pk_product_stats'))
    )
    op.create_index('ix_product_stats_as_of', 'product_stats', ['as_of'], unique=False)
    op.create_table('product_pairs',
    sa.Column('product_a', sa.Uuid(), nullable=False),
    sa.Column('product_b', sa.Uuid(), nullable=False),
    sa.Column('together', sa.Integer(), nullable=False),
    sa.Column('weight', sa.Float(), nullable=False),
    sa.Column('as_of', sa.Date(), nullable=False),
    sa.CheckConstraint('product_a < product_b', name='ck_product_pairs_ordered'),
    sa.ForeignKeyConstraint(['product_a'], ['products.id'], name=op.f('fk_product_pairs_product_a_products'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['product_b'], ['products.id'], name=op.f('fk_product_pairs_product_b_products'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('product_a', 'product_b', name=op.f('pk_product_pairs'))
    )
    op.create_index('ix_product_pairs_product_b', 'product_pairs', ['product_b'], unique=False)
    op.create_index('ix_product_pairs_as_of', 'product_pairs', ['as_of'], unique=False)
    op.create_table('product_views',
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('product_id', sa.Uuid(), nullable=False),
    sa.Column('views', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_product_views_product_id_products'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('day', 'product_id', name=op.f('pk_product_views'))
    )
    op.create_table('product_similar',
    sa.Column('product_id', sa.Uuid(), nullable=False),
    sa.Column('content_hash', sa.String(length=32), nullable=False),
    sa.Column('computed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('related', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_product_similar_product_id_products'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('product_id', name=op.f('pk_product_similar'))
    )
    op.create_table('recommendation_state',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('cursor_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('cursor_id', sa.Uuid(), nullable=True),
    sa.Column('trending', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('trending_built_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('trending_dirty', sa.Boolean(), nullable=False),
    sa.Column('pruned_on', sa.Date(), nullable=True),
    sa.CheckConstraint('id = 1', name='ck_recommendation_state_singleton'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_recommendation_state'))
    )
    op.create_table('recommendation_overrides',
    sa.Column('product_id', sa.Uuid(), nullable=False),
    sa.Column('related_id', sa.Uuid(), nullable=False),
    sa.Column('action', sa.Enum('PIN', 'EXCLUDE', name='recommendation_override_action'), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.CheckConstraint('product_id <> related_id', name='ck_recommendation_override_distinct'),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_recommendation_overrides_product_id_products'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['related_id'], ['products.id'], name=op.f('fk_recommendation_overrides_related_id_products'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_recommendation_overrides')),
    sa.UniqueConstraint('product_id', 'related_id', name='uq_recommendation_override_pair')
    )
    op.create_index(op.f('ix_recommendation_overrides_product_id'), 'recommendation_overrides', ['product_id'], unique=False)
    op.create_index(op.f('ix_recommendation_overrides_related_id'), 'recommendation_overrides', ['related_id'], unique=False)
    op.create_index('ix_order_events_kind_created', 'order_events', ['kind', 'created_at', 'id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_order_events_kind_created', table_name='order_events')
    op.drop_index(op.f('ix_recommendation_overrides_related_id'), table_name='recommendation_overrides')
    op.drop_index(op.f('ix_recommendation_overrides_product_id'), table_name='recommendation_overrides')
    op.drop_table('recommendation_overrides')
    sa.Enum(name='recommendation_override_action').drop(op.get_bind(), checkfirst=True)
    op.drop_table('recommendation_state')
    op.drop_table('product_similar')
    op.drop_table('product_views')
    op.drop_index('ix_product_pairs_as_of', table_name='product_pairs')
    op.drop_index('ix_product_pairs_product_b', table_name='product_pairs')
    op.drop_table('product_pairs')
    op.drop_index('ix_product_stats_as_of', table_name='product_stats')
    op.drop_table('product_stats')
