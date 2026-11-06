"""agent_tokens_and_audit

Add agent_tokens and agent_audit_logs tables for AI shopping agents.
Tokens are stored as SHA-256 hashes with fine-grained scopes, dual spend caps,
and immutable execution audit logs.

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-11-06 07:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "c4d5e6f7a8b9"
down_revision: str | Sequence[str] | None = "b3c4d5e6f7a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_tokens",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("token_prefix", sa.String(length=16), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "scopes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("max_spend_per_order_minor", sa.Integer(), nullable=True),
        sa.Column("max_lifetime_spend_minor", sa.Integer(), nullable=True),
        sa.Column("spent_so_far_minor", sa.Integer(), server_default="0", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(op.f("ix_agent_tokens_customer_id"), "agent_tokens", ["customer_id"], unique=False)
    op.create_index(op.f("ix_agent_tokens_token_hash"), "agent_tokens", ["token_hash"], unique=True)

    op.create_table(
        "agent_audit_logs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("token_id", sa.Uuid(), nullable=True),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("tool_name", sa.String(length=80), nullable=False),
        sa.Column(
            "arguments",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("latency_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["token_id"], ["agent_tokens.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_agent_audit_logs_created_at"), "agent_audit_logs", ["created_at"], unique=False)
    op.create_index(op.f("ix_agent_audit_logs_customer_id"), "agent_audit_logs", ["customer_id"], unique=False)
    op.create_index(op.f("ix_agent_audit_logs_token_id"), "agent_audit_logs", ["token_id"], unique=False)
    op.create_index(op.f("ix_agent_audit_logs_tool_name"), "agent_audit_logs", ["tool_name"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_audit_logs_tool_name"), table_name="agent_audit_logs")
    op.drop_index(op.f("ix_agent_audit_logs_token_id"), table_name="agent_audit_logs")
    op.drop_index(op.f("ix_agent_audit_logs_customer_id"), table_name="agent_audit_logs")
    op.drop_index(op.f("ix_agent_audit_logs_created_at"), table_name="agent_audit_logs")
    op.drop_table("agent_audit_logs")

    op.drop_index(op.f("ix_agent_tokens_token_hash"), table_name="agent_tokens")
    op.drop_index(op.f("ix_agent_tokens_customer_id"), table_name="agent_tokens")
    op.drop_table("agent_tokens")
