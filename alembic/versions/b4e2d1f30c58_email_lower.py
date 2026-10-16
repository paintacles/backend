"""email_lower

Emails are case-insensitive identities. Lowercase every stored email and add a unique index
on lower(email). If two accounts differ only by case the upgrade stops and lists them: merging
accounts is a decision for a person, never for a migration.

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
    bind = op.get_bind()
    dupes = bind.execute(sa.text(
        "SELECT lower(email) AS e, count(*) AS n FROM customers GROUP BY lower(email) HAVING count(*) > 1"
    )).all()
    if dupes:
        listing = ", ".join(f"{row.e} x{row.n}" for row in dupes[:20])
        raise RuntimeError(
            "customers differing only by email case must be resolved by hand first: " + listing
        )
    op.execute("UPDATE customers SET email = lower(email) WHERE email <> lower(email)")
    op.create_index('uq_customers_email_lower', 'customers', [sa.text('lower(email)')], unique=True)


def downgrade() -> None:
    op.drop_index('uq_customers_email_lower', table_name='customers')
