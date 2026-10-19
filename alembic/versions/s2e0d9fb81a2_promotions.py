"""promotions: offers, the coupons customers hold, and the redemption ledger

Revision ID: s2e0d9fb81a2
Revises: r1d9c8ea7091
Create Date: 2026-10-19 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 's2e0d9fb81a2'
down_revision: str | Sequence[str] | None = 'r1d9c8ea7091'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'promotions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('title', sa.String(length=120), nullable=False),
        sa.Column('description', sa.String(length=500), nullable=True),
        sa.Column('code', sa.String(length=32), nullable=True),
        sa.Column('audience', sa.String(length=16), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('percent_bp', sa.Integer(), nullable=True),
        sa.Column('amount_usd_minor', sa.Integer(), nullable=True),
        sa.Column('max_discount_usd_minor', sa.Integer(), nullable=True),
        sa.Column('min_subtotal_usd_minor', sa.Integer(), nullable=True),
        sa.Column('scope', sa.String(length=16), nullable=False),
        sa.Column('scope_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
        sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ends_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('total_cap', sa.Integer(), nullable=True),
        sa.Column('per_customer_cap', sa.Integer(), server_default='1', nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('activated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('qualification', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('max_discoveries', sa.Integer(), nullable=True),
        sa.Column('created_by', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("kind IN ('percent', 'fixed_amount')", name=op.f('ck_promotions_kind_known')),
        sa.CheckConstraint("audience IN ('public', 'qualified', 'loyalty', 'egg', 'personal')", name=op.f('ck_promotions_audience_known')),
        sa.CheckConstraint("scope IN ('order', 'collections', 'products')", name=op.f('ck_promotions_scope_known')),
        sa.CheckConstraint("status IN ('draft', 'active', 'expired', 'archived')", name=op.f('ck_promotions_status_known')),
        sa.CheckConstraint('ends_at > starts_at', name=op.f('ck_promotions_window_ordered')),
        sa.CheckConstraint(
            "(kind = 'percent' AND percent_bp BETWEEN 1 AND 10000 AND amount_usd_minor IS NULL)"
            " OR (kind = 'fixed_amount' AND amount_usd_minor >= 1 AND percent_bp IS NULL)",
            name=op.f('ck_promotions_value_matches_kind'),
        ),
        sa.CheckConstraint('per_customer_cap >= 1', name=op.f('ck_promotions_per_customer_cap_positive')),
        sa.CheckConstraint('total_cap IS NULL OR total_cap >= 1', name=op.f('ck_promotions_total_cap_positive')),
        sa.CheckConstraint('max_discoveries IS NULL OR max_discoveries BETWEEN 1 AND 1000', name=op.f('ck_promotions_discoveries_bounded')),
        sa.CheckConstraint("audience <> 'egg' OR max_discoveries IS NOT NULL", name=op.f('ck_promotions_egg_has_discovery_limit')),
        sa.CheckConstraint("ends_at - starts_at < interval '90 days'", name=op.f('ck_promotions_window_bounded')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_promotions')),
    )
    op.create_index('uq_promotions_code', 'promotions', ['code'], unique=True, postgresql_where=sa.text('code IS NOT NULL'))
    op.create_index('ix_promotions_status_ends', 'promotions', ['status', 'ends_at'])

    op.create_table(
        'promotion_grants',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('promotion_id', sa.Uuid(), nullable=False),
        sa.Column('customer_id', sa.Uuid(), nullable=False),
        sa.Column('source', sa.String(length=16), nullable=False),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('issued_by', sa.String(length=255), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('used_order_id', sa.Uuid(), nullable=True),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_by', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('available', 'used', 'expired', 'revoked')", name=op.f('ck_promotion_grants_status_known')),
        sa.ForeignKeyConstraint(['promotion_id'], ['promotions.id'], name=op.f('fk_promotion_grants_promotion_id_promotions'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_promotion_grants_customer_id_customers'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['used_order_id'], ['orders.id'], name=op.f('fk_promotion_grants_used_order_id_orders'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_promotion_grants')),
        sa.UniqueConstraint('promotion_id', 'customer_id', name='uq_grant_promotion_customer'),
    )
    op.create_index(op.f('ix_promotion_grants_promotion_id'), 'promotion_grants', ['promotion_id'])
    op.create_index('ix_grants_customer_status', 'promotion_grants', ['customer_id', 'status', 'expires_at'])

    op.create_table(
        'promotion_redemptions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('promotion_id', sa.Uuid(), nullable=False),
        sa.Column('customer_id', sa.Uuid(), nullable=False),
        sa.Column('order_id', sa.Uuid(), nullable=False),
        sa.Column('grant_id', sa.Uuid(), nullable=True),
        sa.Column('discount_minor', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('settled_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('held', 'consumed', 'released')", name=op.f('ck_promotion_redemptions_status_known')),
        sa.ForeignKeyConstraint(['promotion_id'], ['promotions.id'], name=op.f('fk_promotion_redemptions_promotion_id_promotions'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_promotion_redemptions_customer_id_customers'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id'], name=op.f('fk_promotion_redemptions_order_id_orders'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['grant_id'], ['promotion_grants.id'], name=op.f('fk_promotion_redemptions_grant_id_promotion_grants'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_promotion_redemptions')),
        sa.UniqueConstraint('order_id', name='uq_redemption_order'),
    )
    op.create_index('ix_redemptions_promotion_status', 'promotion_redemptions', ['promotion_id', 'status'])
    op.create_index('ix_redemptions_customer_promotion', 'promotion_redemptions', ['customer_id', 'promotion_id', 'status'])

    op.add_column('carts', sa.Column('promotion_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f('fk_carts_promotion_id_promotions'), 'carts', 'promotions', ['promotion_id'], ['id'], ondelete='SET NULL')
    op.add_column('order_items', sa.Column('discount_minor', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('order_items', 'discount_minor')
    op.drop_constraint(op.f('fk_carts_promotion_id_promotions'), 'carts', type_='foreignkey')
    op.drop_column('carts', 'promotion_id')
    op.drop_index('ix_redemptions_customer_promotion', table_name='promotion_redemptions')
    op.drop_index('ix_redemptions_promotion_status', table_name='promotion_redemptions')
    op.drop_table('promotion_redemptions')
    op.drop_index('ix_grants_customer_status', table_name='promotion_grants')
    op.drop_index(op.f('ix_promotion_grants_promotion_id'), table_name='promotion_grants')
    op.drop_table('promotion_grants')
    op.drop_index('ix_promotions_status_ends', table_name='promotions')
    op.drop_index('uq_promotions_code', table_name='promotions')
    op.drop_table('promotions')
