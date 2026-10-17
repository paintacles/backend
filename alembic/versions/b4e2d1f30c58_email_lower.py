"""email_lower

Emails are case-insensitive identities (the app stores them lowercase): unique index on
lower(email).

Revision ID: b4e2d1f30c58
Revises: a3f1c0d29b47
Create Date: 2026-10-16 13:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'b4e2d1f30c58'
down_revision: str | Sequence[str] | None = 'a3f1c0d29b47'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index('uq_customers_email_lower', 'customers', [sa.text('lower(email)')], unique=True)


def downgrade() -> None:
    op.drop_index('uq_customers_email_lower', table_name='customers')
