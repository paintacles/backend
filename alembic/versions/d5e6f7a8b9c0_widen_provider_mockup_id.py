"""widen_provider_mockup_id

Printify mockup ids are `{product id}_{variant id}_{camera id}_{camera label}`. With a long
camera label or variant id they pass 64 characters, and the bulk insert of a product's images
failed with StringDataRightTruncationError. The id is an opaque supplier key, so the column
takes any length.

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-11-10 14:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "d5e6f7a8b9c0"
down_revision: str | Sequence[str] | None = "c4d5e6f7a8b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "product_images",
        "provider_mockup_id",
        existing_type=sa.String(length=64),
        type_=sa.Text(),
        existing_nullable=True,
    )


def downgrade() -> None:
    # Ids longer than 64 characters are cut so the narrower column accepts them; the next
    # content refresh re-learns the full id from the supplier.
    op.alter_column(
        "product_images",
        "provider_mockup_id",
        existing_type=sa.Text(),
        type_=sa.String(length=64),
        existing_nullable=True,
        postgresql_using="left(provider_mockup_id, 64)",
    )
