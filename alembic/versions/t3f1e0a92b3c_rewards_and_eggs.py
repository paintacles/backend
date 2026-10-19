"""rewards: birthday month, order totals in USD, promotion announcements

Revision ID: t3f1e0a92b3c
Revises: s2e0d9fb81a2
Create Date: 2026-10-19 18:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 't3f1e0a92b3c'
down_revision: str | Sequence[str] | None = 's2e0d9fb81a2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('customers', sa.Column('birthday_month', sa.SmallInteger(), nullable=True))
    op.add_column('customers', sa.Column('birthday_set_at', sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        op.f('ck_customers_birthday_month_valid'), 'customers', 'birthday_month BETWEEN 1 AND 12'
    )

    op.add_column('orders', sa.Column('total_usd_minor', sa.Integer(), server_default='0', nullable=False))
    # Orders already placed: USD ones are their total; others are converted back with the rate
    # frozen in their breakdown (every supported currency has two decimals), rounded down.
    op.execute("UPDATE orders SET total_usd_minor = total_minor WHERE currency = 'USD'")
    op.execute(
        "UPDATE orders SET total_usd_minor = floor(total_minor / "
        "(price_breakdown->'fx'->>'per_usd')::numeric) "
        "WHERE currency <> 'USD' AND (price_breakdown->'fx'->>'per_usd') IS NOT NULL"
    )
    op.execute(
        "UPDATE orders SET total_usd_minor = total_minor "
        "WHERE currency <> 'USD' AND (price_breakdown->'fx'->>'per_usd') IS NULL"
    )

    op.add_column('promotions', sa.Column('announce', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('promotions', sa.Column('announce_cursor', sa.Uuid(), nullable=True))
    op.add_column('promotions', sa.Column('announced_at', sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        'promotion_notices',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('promotion_id', sa.Uuid(), nullable=False),
        sa.Column('customer_id', sa.Uuid(), nullable=False),
        sa.Column('stage', sa.String(length=16), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("stage IN ('announce', 'issued', 'half', 'expiry')", name=op.f('ck_promotion_notices_stage_known')),
        sa.ForeignKeyConstraint(['promotion_id'], ['promotions.id'], name=op.f('fk_promotion_notices_promotion_id_promotions'), ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_promotion_notices_customer_id_customers'), ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_promotion_notices')),
        sa.UniqueConstraint('promotion_id', 'customer_id', 'stage', name='uq_notice_stage'),
    )
    op.create_index(op.f('ix_promotion_notices_promotion_id'), 'promotion_notices', ['promotion_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_promotion_notices_promotion_id'), table_name='promotion_notices')
    op.drop_table('promotion_notices')
    op.drop_column('promotions', 'announced_at')
    op.drop_column('promotions', 'announce_cursor')
    op.drop_column('promotions', 'announce')
    op.drop_column('orders', 'total_usd_minor')
    op.drop_constraint(op.f('ck_customers_birthday_month_valid'), 'customers', type_='check')
    op.drop_column('customers', 'birthday_set_at')
    op.drop_column('customers', 'birthday_month')
