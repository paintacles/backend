"""reviews: reviews, history, requests, product rating counters

Revision ID: x7f6e5d4a3b2
Revises: w6e5d4c3f2a1
Create Date: 2026-10-19 11:32:02.605445

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'x7f6e5d4a3b2'
down_revision: str | Sequence[str] | None = 'w6e5d4c3f2a1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('review_requests',
    sa.Column('customer_id', sa.Uuid(), nullable=False),
    sa.Column('product_id', sa.Uuid(), nullable=False),
    sa.Column('order_id', sa.Uuid(), nullable=False),
    sa.Column('order_item_id', sa.Uuid(), nullable=False),
    sa.Column('opens_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('request_handled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('reminder_handled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_review_requests_customer_id_customers'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_review_requests_order_id_orders'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['order_item_id'], ['order_items.id'], name=op.f('fk_review_requests_order_item_id_order_items'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_review_requests_product_id_products'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_review_requests')),
    sa.UniqueConstraint('order_item_id', name=op.f('uq_review_requests_order_item_id'))
    )
    op.create_index('ix_review_requests_customer_product', 'review_requests', ['customer_id', 'product_id'], unique=False)
    op.create_index(op.f('ix_review_requests_order_id'), 'review_requests', ['order_id'], unique=False)
    op.create_index('ix_review_requests_to_send', 'review_requests', ['opens_at'], unique=False, postgresql_where=sa.text('request_handled_at IS NULL'), sqlite_where=sa.text('request_handled_at IS NULL'))
    op.create_table('reviews',
    sa.Column('customer_id', sa.Uuid(), nullable=False),
    sa.Column('product_id', sa.Uuid(), nullable=False),
    sa.Column('order_id', sa.Uuid(), nullable=False),
    sa.Column('order_item_id', sa.Uuid(), nullable=True),
    sa.Column('rating', sa.SmallInteger(), nullable=False),
    sa.Column('title', sa.String(length=120), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('status', sa.Enum('PENDING', 'APPROVED', 'REJECTED', 'HIDDEN', name='review_status'), nullable=False),
    sa.Column('source', sa.Enum('CUSTOMER', 'ADMIN_ENTERED', name='review_source'), nullable=False),
    sa.Column('bulk_checkout', sa.Boolean(), nullable=False),
    sa.Column('author_name', sa.String(length=80), nullable=False),
    sa.Column('anonymized_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('flag_reasons', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('edit_until', sa.DateTime(timezone=True), nullable=False),
    sa.Column('edit_count', sa.SmallInteger(), nullable=False),
    sa.Column('edited_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('moderated_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('moderated_by', sa.String(length=255), nullable=True),
    sa.Column('store_reply', sa.Text(), nullable=True),
    sa.Column('store_reply_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('store_reply_by', sa.String(length=255), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('edit_count BETWEEN 0 AND 1', name=op.f('ck_reviews_review_edit_once')),
    sa.CheckConstraint('length(body) BETWEEN 10 AND 2000', name=op.f('ck_reviews_review_body_length')),
    sa.CheckConstraint('rating BETWEEN 1 AND 5', name=op.f('ck_reviews_review_rating_range')),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_reviews_customer_id_customers'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_reviews_order_id_orders'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['order_item_id'], ['order_items.id'], name=op.f('fk_reviews_order_item_id_order_items'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_reviews_product_id_products'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_reviews')),
    sa.UniqueConstraint('customer_id', 'product_id', name='uq_review_customer_product')
    )
    op.create_index(op.f('ix_reviews_customer_id'), 'reviews', ['customer_id'], unique=False)
    op.create_index(op.f('ix_reviews_order_id'), 'reviews', ['order_id'], unique=False)
    op.create_index('ix_reviews_product_approved', 'reviews', ['product_id', 'submitted_at'], unique=False, postgresql_where=sa.text("status = 'APPROVED'"), sqlite_where=sa.text("status = 'APPROVED'"))
    op.create_index('ix_reviews_status_submitted', 'reviews', ['status', 'submitted_at'], unique=False)
    op.create_table('review_events',
    sa.Column('review_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('from_status', sa.String(length=16), nullable=True),
    sa.Column('to_status', sa.String(length=16), nullable=True),
    sa.Column('actor', sa.String(length=255), nullable=False),
    sa.Column('note', sa.String(length=500), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['review_id'], ['reviews.id'], name=op.f('fk_review_events_review_id_reviews'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_review_events'))
    )
    op.create_index(op.f('ix_review_events_review_id'), 'review_events', ['review_id'], unique=False)
    op.add_column('products', sa.Column('rating_1_count', sa.Integer(), server_default='0', nullable=False))
    op.add_column('products', sa.Column('rating_2_count', sa.Integer(), server_default='0', nullable=False))
    op.add_column('products', sa.Column('rating_3_count', sa.Integer(), server_default='0', nullable=False))
    op.add_column('products', sa.Column('rating_4_count', sa.Integer(), server_default='0', nullable=False))
    op.add_column('products', sa.Column('rating_5_count', sa.Integer(), server_default='0', nullable=False))
    op.add_column('products', sa.Column('rating_count', sa.Integer(), sa.Computed('rating_1_count + rating_2_count + rating_3_count + rating_4_count + rating_5_count', persisted=True), nullable=False))
    op.add_column('products', sa.Column('rating_avg', sa.Numeric(precision=3, scale=2, asdecimal=False), sa.Computed('ROUND(1.0 * (rating_1_count + 2 * rating_2_count + 3 * rating_3_count + 4 * rating_4_count + 5 * rating_5_count) / NULLIF(rating_1_count + rating_2_count + rating_3_count + rating_4_count + rating_5_count, 0), 2)', persisted=True), nullable=True))
    # Hand-added: autogenerate does not see check constraints on an existing table.
    op.create_check_constraint(
        op.f('ck_products_rating_counts_not_negative'), 'products',
        'rating_1_count >= 0 AND rating_2_count >= 0 AND rating_3_count >= 0'
        ' AND rating_4_count >= 0 AND rating_5_count >= 0')
    op.create_index('ix_products_status_rating_avg', 'products', ['status', 'rating_avg'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_products_status_rating_avg', table_name='products')
    op.drop_constraint(op.f('ck_products_rating_counts_not_negative'), 'products', type_='check')
    op.drop_column('products', 'rating_avg')
    op.drop_column('products', 'rating_count')
    op.drop_column('products', 'rating_5_count')
    op.drop_column('products', 'rating_4_count')
    op.drop_column('products', 'rating_3_count')
    op.drop_column('products', 'rating_2_count')
    op.drop_column('products', 'rating_1_count')
    op.drop_index(op.f('ix_review_events_review_id'), table_name='review_events')
    op.drop_table('review_events')
    op.drop_index('ix_reviews_status_submitted', table_name='reviews')
    op.drop_index('ix_reviews_product_approved', table_name='reviews', postgresql_where=sa.text("status = 'APPROVED'"), sqlite_where=sa.text("status = 'APPROVED'"))
    op.drop_index(op.f('ix_reviews_order_id'), table_name='reviews')
    op.drop_index(op.f('ix_reviews_customer_id'), table_name='reviews')
    op.drop_table('reviews')
    op.drop_index('ix_review_requests_to_send', table_name='review_requests', postgresql_where=sa.text('request_handled_at IS NULL'), sqlite_where=sa.text('request_handled_at IS NULL'))
    op.drop_index(op.f('ix_review_requests_order_id'), table_name='review_requests')
    op.drop_index('ix_review_requests_customer_product', table_name='review_requests')
    op.drop_table('review_requests')
    # Native enums outlive their tables; drop them so a later upgrade can create them again.
    sa.Enum(name='review_status').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='review_source').drop(op.get_bind(), checkfirst=True)
