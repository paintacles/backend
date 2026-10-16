"""shipping_profiles

Provider shipping rates (Printify profiles), the fallback when a live quote is unavailable. No
seed rows: a product has no saved shipping rates until its first sync (fail closed).

Revision ID: f8c6b5d74a9c
Revises: e7b5a4c63f8b
Create Date: 2026-10-16 13:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'f8c6b5d74a9c'
down_revision: str | Sequence[str] | None = 'e7b5a4c63f8b'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'provider_shipping_profiles',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('provider', sa.String(length=32), nullable=False),
        sa.Column('blueprint_id', sa.Integer(), nullable=False),
        sa.Column('print_provider_id', sa.Integer(), nullable=False),
        sa.Column('variant_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
        sa.Column('countries', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
        sa.Column('first_item_minor', sa.Integer(), nullable=False),
        sa.Column('additional_item_minor', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('handling_days', sa.Integer(), nullable=True),
        sa.Column('synced_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_provider_shipping_profiles')),
    )
    op.create_index('ix_shipping_profiles_pair', 'provider_shipping_profiles', ['provider', 'blueprint_id', 'print_provider_id'])


def downgrade() -> None:
    op.drop_index('ix_shipping_profiles_pair', table_name='provider_shipping_profiles')
    op.drop_table('provider_shipping_profiles')
