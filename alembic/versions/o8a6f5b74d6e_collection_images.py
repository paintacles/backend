"""collection images: a banner and a card picture per collection

Revision ID: o8a6f5b74d6e
Revises: a8c2e5f1b739
Create Date: 2026-10-18 20:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'o8a6f5b74d6e'
down_revision: str | Sequence[str] | None = 'a8c2e5f1b739'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'collection_images',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('collection_id', sa.Uuid(), nullable=False),
        sa.Column('slot', sa.String(length=16), nullable=False),
        sa.Column('url', sa.Text(), nullable=False),
        sa.Column('alt', sa.String(length=255), nullable=False),
        sa.Column('width_px', sa.Integer(), nullable=True),
        sa.Column('height_px', sa.Integer(), nullable=True),
        sa.Column('renditions', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
        sa.Column('rendition_status', sa.String(length=16), server_default='pending', nullable=False),
        sa.Column('rendition_error', sa.String(length=64), nullable=True),
        sa.Column('rendition_attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("slot IN ('banner', 'card')", name=op.f('ck_collection_images_slot')),
        sa.ForeignKeyConstraint(['collection_id'], ['collections.id'], name=op.f('fk_collection_images_collection_id_collections'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_collection_images')),
        sa.UniqueConstraint('collection_id', 'slot', name='uq_collection_images_slot'),
    )
    op.create_index(op.f('ix_collection_images_collection_id'), 'collection_images', ['collection_id'])
    op.create_index(op.f('ix_collection_images_rendition_status'), 'collection_images', ['rendition_status'])


def downgrade() -> None:
    op.drop_index(op.f('ix_collection_images_rendition_status'), table_name='collection_images')
    op.drop_index(op.f('ix_collection_images_collection_id'), table_name='collection_images')
    op.drop_table('collection_images')
