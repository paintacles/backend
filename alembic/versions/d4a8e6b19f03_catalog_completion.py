"""catalog_completion

Three append-only / write-once tables:

- upload_grants: signed browser uploads and their lifecycle (pending, finalized,
  rejected, expired). Finalize is the only way an uploaded object becomes artwork.
- order_print_files: provider variant id and print-file URLs frozen onto each order
  line at checkout, so editing a variant mapping later cannot change a sold order.
- variant_price_changes: audit trail of retail price edits (actor, reason, old/new).

No backfill: orders created before this revision have no order_print_files row and
route from the live mapping (flagged map_legacy in the fulfillment record).

Revision ID: d4a8e6b19f03
Revises: c3d91a7e5b42
Create Date: 2026-10-15 20:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'd4a8e6b19f03'
down_revision: str | Sequence[str] | None = 'c3d91a7e5b42'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('upload_grants',
    sa.Column('storage_key', sa.String(length=1024), nullable=False),
    sa.Column('owner_type', sa.String(length=32), nullable=False),
    sa.Column('owner_id', sa.Uuid(), nullable=False),
    sa.Column('content_type', sa.String(length=128), nullable=False),
    sa.Column('created_by', sa.String(length=255), nullable=False),
    sa.Column('status', sa.Enum('PENDING', 'FINALIZED', 'REJECTED', 'EXPIRED', name='upload_grant_status'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('asset_id', sa.Uuid(), nullable=True),
    sa.Column('reason', sa.String(length=500), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['asset_id'], ['artwork_assets.id'], name=op.f('fk_upload_grants_asset_id_artwork_assets'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_upload_grants')),
    sa.UniqueConstraint('storage_key', name=op.f('uq_upload_grants_storage_key'))
    )
    op.create_index(op.f('ix_upload_grants_owner_id'), 'upload_grants', ['owner_id'], unique=False)
    op.create_index(op.f('ix_upload_grants_status'), 'upload_grants', ['status'], unique=False)
    op.create_table('order_print_files',
    sa.Column('order_item_id', sa.Uuid(), nullable=False),
    sa.Column('provider', sa.String(length=32), nullable=False),
    sa.Column('provider_variant_id', sa.String(length=255), nullable=True),
    sa.Column('urls', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['order_item_id'], ['order_items.id'], name=op.f('fk_order_print_files_order_item_id_order_items'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_order_print_files'))
    )
    op.create_index(op.f('ix_order_print_files_order_item_id'), 'order_print_files', ['order_item_id'], unique=True)
    op.create_table('variant_price_changes',
    sa.Column('variant_id', sa.Uuid(), nullable=True),
    sa.Column('product_id', sa.Uuid(), nullable=True),
    sa.Column('sku', sa.String(length=128), nullable=False),
    sa.Column('old_price_minor', sa.Integer(), nullable=False),
    sa.Column('new_price_minor', sa.Integer(), nullable=False),
    sa.Column('old_compare_at_minor', sa.Integer(), nullable=True),
    sa.Column('new_compare_at_minor', sa.Integer(), nullable=True),
    sa.Column('actor', sa.String(length=255), nullable=False),
    sa.Column('reason', sa.String(length=1000), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['product_id'], ['products.id'], name=op.f('fk_variant_price_changes_product_id_products'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['variant_id'], ['variants.id'], name=op.f('fk_variant_price_changes_variant_id_variants'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_variant_price_changes'))
    )
    op.create_index(op.f('ix_variant_price_changes_product_id'), 'variant_price_changes', ['product_id'], unique=False)
    op.create_index(op.f('ix_variant_price_changes_variant_id'), 'variant_price_changes', ['variant_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_variant_price_changes_variant_id'), table_name='variant_price_changes')
    op.drop_index(op.f('ix_variant_price_changes_product_id'), table_name='variant_price_changes')
    op.drop_table('variant_price_changes')
    op.drop_index(op.f('ix_order_print_files_order_item_id'), table_name='order_print_files')
    op.drop_table('order_print_files')
    op.drop_index(op.f('ix_upload_grants_status'), table_name='upload_grants')
    op.drop_index(op.f('ix_upload_grants_owner_id'), table_name='upload_grants')
    op.drop_table('upload_grants')
    # Native enum types are not dropped with their table.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TYPE IF EXISTS upload_grant_status")
