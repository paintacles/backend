"""custom_design_quotes

A bulk quote can ask for a design that is not in the catalog: no product, a flag, and the kind of
product (a category handle) the customer leaned towards. Old rows are catalog requests.

Revision ID: c1f2e3d4a5b6
Revises: b0e1d2c3a4f5
Create Date: 2026-11-11 12:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "c1f2e3d4a5b6"
down_revision: str | Sequence[str] | None = "b0e1d2c3a4f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "bulk_quotes",
        sa.Column("custom_design", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("bulk_quotes", sa.Column("custom_kind", sa.String(length=100), nullable=True))
    op.create_check_constraint(
        "ck_bulk_quotes_kind_needs_custom",
        "bulk_quotes",
        "custom_kind IS NULL OR custom_design",
    )


def downgrade() -> None:
    op.drop_constraint("ck_bulk_quotes_kind_needs_custom", "bulk_quotes", type_="check")
    op.drop_column("bulk_quotes", "custom_kind")
    op.drop_column("bulk_quotes", "custom_design")
