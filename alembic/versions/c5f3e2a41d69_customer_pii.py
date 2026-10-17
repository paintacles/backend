"""customer_pii

Personal data at rest and the account currency preference:

- customers.phone (required) and addresses.phone hold ciphertext (core/crypto.py,
  AES-256-GCM), so both columns become Text.
- customers.preferred_currency (default USD).
- customer_access_log: append-only record of admin reads of decrypted personal data.

Revision ID: c5f3e2a41d69
Revises: b4e2d1f30c58
Create Date: 2026-10-16 13:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'c5f3e2a41d69'
down_revision: str | Sequence[str] | None = 'b4e2d1f30c58'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column('customers', 'phone', existing_type=sa.String(length=40), type_=sa.Text(), nullable=False)
    op.alter_column('addresses', 'phone', existing_type=sa.String(length=40), type_=sa.Text(), existing_nullable=True)
    op.add_column('customers', sa.Column('preferred_currency', sa.String(length=3), server_default='USD', nullable=False))
    op.create_table(
        'customer_access_log',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('customer_id', sa.Uuid(), nullable=True),
        sa.Column('admin_actor', sa.String(length=255), nullable=False),
        sa.Column('field', sa.String(length=40), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_customer_access_log_customer_id_customers'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_customer_access_log')),
    )
    op.create_index(op.f('ix_customer_access_log_customer_id'), 'customer_access_log', ['customer_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_customer_access_log_customer_id'), table_name='customer_access_log')
    op.drop_table('customer_access_log')
    op.drop_column('customers', 'preferred_currency')
    op.alter_column('addresses', 'phone', existing_type=sa.Text(), type_=sa.String(length=40), existing_nullable=True)
    op.alter_column('customers', 'phone', existing_type=sa.Text(), type_=sa.String(length=40), nullable=True)
