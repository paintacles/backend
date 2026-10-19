"""notify feedback loop: suppression list, email preferences, delivery state

Revision ID: n7f5e4a63c5d
Revises: m6e4d3f52b4c
Create Date: 2026-10-17 18:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'n7f5e4a63c5d'
down_revision: str | Sequence[str] | None = 'm6e4d3f52b4c'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Hand-written: autogenerate does not diff enum members. Native enums store member NAMES.
    # Rows written before this revision as FAILED with the text "claimed" are left as they are:
    # PostgreSQL cannot use a value added in the same transaction, and the service treats
    # FAILED and CLAIMED alike (both stay sendable on retry), so no backfill is needed.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TYPE notification_status ADD VALUE IF NOT EXISTS 'CLAIMED'")
    op.add_column('notification_log', sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('notification_log', sa.Column('bounced_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('notification_log', sa.Column('last_event', sa.String(length=32), nullable=True))
    op.create_index(op.f('ix_notification_log_provider_ref'), 'notification_log', ['provider_ref'], unique=False)
    op.create_table('email_suppressions',
    sa.Column('email', sa.String(length=320), nullable=False),
    sa.Column('reason', sa.Enum('HARD_BOUNCE', 'COMPLAINT', 'BLOCKED', 'UNSUBSCRIBE', name='suppression_reason'), nullable=False),
    sa.Column('source_ref', sa.String(length=255), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_email_suppressions')),
    sa.UniqueConstraint('email', name=op.f('uq_email_suppressions_email'))
    )
    op.create_table('customer_email_preferences',
    sa.Column('customer_id', sa.Uuid(), nullable=False),
    sa.Column('category', sa.String(length=32), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name=op.f('fk_customer_email_preferences_customer_id_customers'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_customer_email_preferences')),
    sa.UniqueConstraint('customer_id', 'category', name='uq_email_pref_category')
    )
    op.create_index(op.f('ix_customer_email_preferences_customer_id'), 'customer_email_preferences', ['customer_id'], unique=False)


def downgrade() -> None:
    # The CLAIMED enum value is intentionally left in place: PostgreSQL cannot drop enum values
    # in a migration-safe way, and it is inert once the code stops writing it.
    op.drop_index(op.f('ix_customer_email_preferences_customer_id'), table_name='customer_email_preferences')
    op.drop_table('customer_email_preferences')
    op.drop_table('email_suppressions')
    sa.Enum(name='suppression_reason').drop(op.get_bind(), checkfirst=True)
    op.drop_index(op.f('ix_notification_log_provider_ref'), table_name='notification_log')
    op.drop_column('notification_log', 'last_event')
    op.drop_column('notification_log', 'bounced_at')
    op.drop_column('notification_log', 'delivered_at')
