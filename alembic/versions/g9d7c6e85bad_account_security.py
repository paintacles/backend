"""account_security

Sessions with rotating refresh tokens, emailed single-use tokens and email confirmation:

- customers.email_verified_at
- auth_sessions: one row per sign-in (refresh token stored as a hash)
- auth_tokens: confirm-email and reset-password tokens (stored as hashes)

Revision ID: g9d7c6e85bad
Revises: f8c6b5d74a9c
Create Date: 2026-10-17 10:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'g9d7c6e85bad'
down_revision: str | Sequence[str] | None = 'f8c6b5d74a9c'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('customers', sa.Column('email_verified_at', sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        'auth_sessions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('customer_id', sa.Uuid(), nullable=False),
        sa.Column('refresh_hash', sa.String(length=64), nullable=False),
        sa.Column('prev_refresh_hash', sa.String(length=64), nullable=True),
        sa.Column('rotated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_reason', sa.String(length=40), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_auth_sessions_customer_id_customers'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_auth_sessions')),
        sa.UniqueConstraint('refresh_hash', name=op.f('uq_auth_sessions_refresh_hash')),
    )
    op.create_index(op.f('ix_auth_sessions_customer_id'), 'auth_sessions', ['customer_id'])
    op.create_index(op.f('ix_auth_sessions_prev_refresh_hash'), 'auth_sessions', ['prev_refresh_hash'])
    op.create_table(
        'auth_tokens',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('customer_id', sa.Uuid(), nullable=False),
        sa.Column('purpose', sa.String(length=20), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('email', sa.String(length=320), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_auth_tokens_customer_id_customers'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_auth_tokens')),
        sa.UniqueConstraint('token_hash', name=op.f('uq_auth_tokens_token_hash')),
    )
    op.create_index(op.f('ix_auth_tokens_customer_id'), 'auth_tokens', ['customer_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_auth_tokens_customer_id'), table_name='auth_tokens')
    op.drop_table('auth_tokens')
    op.drop_index(op.f('ix_auth_sessions_prev_refresh_hash'), table_name='auth_sessions')
    op.drop_index(op.f('ix_auth_sessions_customer_id'), table_name='auth_sessions')
    op.drop_table('auth_sessions')
    op.drop_column('customers', 'email_verified_at')
