"""admin_optional_mfa

The authenticator becomes opt-in. `totp_confirmed_at` marks it as switched on; admins who
already proved a code keep it on. Every secret never proven is dropped, and accounts still in
`pending_mfa` become active and password-only. Unused authenticator
re-enrolment links stop working: an owner reset now switches the authenticator off instead.

Downgrade drops the column only. It does not put anyone back in `pending_mfa`: an admin who
switched the authenticator on after the upgrade keeps their secret and is asked for a code
again, and one without a secret cannot sign in on the old code until an owner resets them.

Revision ID: z9b8c7d6e5f4
Revises: y8a7b6c5d4e3
Create Date: 2026-10-22 14:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "z9b8c7d6e5f4"
down_revision: str | Sequence[str] | None = "y8a7b6c5d4e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "admins", sa.Column("totp_confirmed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        "UPDATE admins SET totp_confirmed_at = updated_at "
        "WHERE totp_last_step IS NOT NULL AND totp_secret IS NOT NULL"
    )
    op.execute(
        "UPDATE admins SET totp_secret = NULL, totp_last_step = NULL "
        "WHERE totp_confirmed_at IS NULL"
    )
    op.execute("UPDATE admins SET status = 'active' WHERE status = 'pending_mfa'")
    op.execute(
        "UPDATE admin_tokens SET used_at = CURRENT_TIMESTAMP "
        "WHERE purpose = 'mfa_setup' AND used_at IS NULL"
    )


def downgrade() -> None:
    op.drop_column("admins", "totp_confirmed_at")
