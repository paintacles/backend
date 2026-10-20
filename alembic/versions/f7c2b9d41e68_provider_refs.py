"""provider_refs

Adapter-owned ids a provider needs to build a valid order line (Printify: product_id,
blueprint_id, print_provider_id, print_positions):

- provider_variant_map.provider_refs: written by the provider sync, never by the artwork flow.
- order_print_files.provider_refs: copied at checkout like the print files, so editing a
  mapping later cannot change how a sold order is sent.

No backfill: the refs come from the provider, so a product refresh (admin
POST /admin/sync/printify/products/{id}/refresh) fills them. Until then the Printify
adapter refuses the line before any request is sent and the order stays paid and unrouted.

Revision ID: f7c2b9d41e68
Revises: d4a8e6b19f03
Create Date: 2026-10-16 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'f7c2b9d41e68'
down_revision: str | Sequence[str] | None = 'd4a8e6b19f03'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("provider_variant_map", "order_print_files"):
        op.add_column(
            table,
            sa.Column(
                "provider_refs",
                postgresql.JSONB(astext_type=sa.Text()),
                server_default="{}",
                nullable=False,
            ),
        )


def downgrade() -> None:
    for table in ("order_print_files", "provider_variant_map"):
        op.drop_column(table, "provider_refs")
