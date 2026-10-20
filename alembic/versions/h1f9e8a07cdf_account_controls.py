"""account_controls

Marketing consent, login lockout counters and account deletion marker on customers.

Revision ID: h1f9e8a07cdf
Revises: g9d7c6e85bad
Create Date: 2026-10-17 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = 'h1f9e8a07cdf'
down_revision: str | Sequence[str] | None = 'g9d7c6e85bad'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('customers', sa.Column('marketing_emails', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('customers', sa.Column('marketing_consent_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('customers', sa.Column('failed_login_count', sa.Integer(), server_default='0', nullable=False))
    op.add_column('customers', sa.Column('failed_login_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('customers', sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True))
    op.add_column('customers', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for column in ('deleted_at', 'locked_until', 'failed_login_at', 'failed_login_count', 'marketing_consent_at', 'marketing_emails'):
        op.drop_column('customers', column)
