"""bulk_orders

Admin-created bulk and event orders: a kind tag, an admin-only pricing record and the regular
subtotal the buyer's saving is measured against. Old orders are `standard` with no record.

Revision ID: b0e1d2c3a4f5
Revises: d5e6f7a8b9c0
Create Date: 2026-11-10 16:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b0e1d2c3a4f5"
down_revision: str | Sequence[str] | None = "d5e6f7a8b9c0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "orders",
        sa.Column("kind", sa.String(length=16), server_default="standard", nullable=False),
    )
    op.add_column(
        "orders", sa.Column("bulk_meta", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("orders", sa.Column("bulk_regular_subtotal_minor", sa.Integer(), nullable=True))
    op.create_check_constraint(op.f("ck_orders_kind_valid"), "orders", "kind IN ('standard','bulk')")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_orders_kind_valid"), "orders", type_="check")
    op.drop_column("orders", "bulk_regular_subtotal_minor")
    op.drop_column("orders", "bulk_meta")
    op.drop_column("orders", "kind")
