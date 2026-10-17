"""fx_rates

Admin-set FX rates for derived prices, with an append-only change trail. No rows are seeded:
EUR, GBP and NGN stay unavailable until an admin sets a rate (fail closed).

Revision ID: e7b5a4c63f8b
Revises: d6a4f3b52e7a
Create Date: 2026-10-16 13:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'e7b5a4c63f8b'
down_revision: str | Sequence[str] | None = 'c5f3e2a41d69'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'currency_rates',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('per_usd', sa.Numeric(precision=18, scale=8), nullable=False),
        sa.Column('round_step_minor', sa.Integer(), nullable=False),
        sa.Column('updated_by', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_currency_rates')),
    )
    op.create_index(op.f('ix_currency_rates_currency'), 'currency_rates', ['currency'], unique=True)
    op.create_table(
        'currency_rate_changes',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('old_per_usd', sa.Numeric(precision=18, scale=8), nullable=True),
        sa.Column('new_per_usd', sa.Numeric(precision=18, scale=8), nullable=False),
        sa.Column('old_step', sa.Integer(), nullable=True),
        sa.Column('new_step', sa.Integer(), nullable=False),
        sa.Column('actor', sa.String(length=255), nullable=False),
        sa.Column('reason', sa.String(length=1000), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_currency_rate_changes')),
    )
    op.create_index(op.f('ix_currency_rate_changes_currency'), 'currency_rate_changes', ['currency'])


def downgrade() -> None:
    op.drop_index(op.f('ix_currency_rate_changes_currency'), table_name='currency_rate_changes')
    op.drop_table('currency_rate_changes')
    op.drop_index(op.f('ix_currency_rates_currency'), table_name='currency_rates')
    op.drop_table('currency_rates')
