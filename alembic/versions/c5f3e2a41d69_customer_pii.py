"""customer_pii

Personal data at rest and the account currency preference:

- customers.phone and addresses.phone become ciphertext (core/crypto.py, AES-256-GCM).
  Existing plaintext values are encrypted in batches; values already starting "v1:" are
  skipped, so a rerun is safe. Downgrade decrypts and therefore needs the same keys.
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


from core.crypto import PREFIX, decrypt_field, encrypt_field

_BATCH = 500
_TARGETS = (('customers', 'customer.phone'), ('addresses', 'address.phone'))


def _rewrite(table: str, label: str, convert) -> None:
    bind = op.get_bind()
    while True:
        rows = bind.execute(
            sa.text(f"SELECT id, phone FROM {table} WHERE phone IS NOT NULL AND {convert.where} LIMIT :n"),
            {"n": _BATCH},
        ).all()
        if not rows:
            return
        for row in rows:
            bind.execute(
                sa.text(f"UPDATE {table} SET phone = :v WHERE id = :id"),
                {"v": convert.fn(row.phone, label), "id": row.id},
            )


class _Enc:
    where = f"phone NOT LIKE '{PREFIX}%'"
    fn = staticmethod(encrypt_field)


class _Dec:
    where = f"phone LIKE '{PREFIX}%'"
    fn = staticmethod(decrypt_field)


def upgrade() -> None:
    for table, _ in _TARGETS:
        op.alter_column(table, 'phone', existing_type=sa.String(length=40), type_=sa.Text(), existing_nullable=True)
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
    for table, label in _TARGETS:
        _rewrite(table, label, _Enc)


def downgrade() -> None:
    for table, label in _TARGETS:
        _rewrite(table, label, _Dec)
    op.drop_index(op.f('ix_customer_access_log_customer_id'), table_name='customer_access_log')
    op.drop_table('customer_access_log')
    op.drop_column('customers', 'preferred_currency')
    for table, _ in _TARGETS:
        op.alter_column(table, 'phone', existing_type=sa.Text(), type_=sa.String(length=40), existing_nullable=True)
