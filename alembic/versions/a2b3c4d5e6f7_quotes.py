"""quotes: personalisation and bulk orders

Revision ID: a2b3c4d5e6f7
Revises: f0a1b2c3d4e5
Create Date: 2026-10-26 00:15:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a2b3c4d5e6f7"
down_revision: str | Sequence[str] | None = "f0a1b2c3d4e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    quote_status = postgresql.ENUM(
        "pending", "completed", "declined", name="quote_status", create_type=False
    )
    quote_status.create(op.get_bind(), checkfirst=True)

    personalisation_category = postgresql.ENUM(
        "text_or_graphic",
        "specific_color",
        "different_product",
        "other",
        name="personalisation_category",
        create_type=False,
    )
    personalisation_category.create(op.get_bind(), checkfirst=True)

    quote_decline_reason = postgresql.ENUM(
        "infeasible",
        "content_policy",
        "timeline",
        "out_of_stock",
        "price_rejected",
        "unresponsive",
        "other",
        name="quote_decline_reason",
        create_type=False,
    )
    quote_decline_reason.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "personalisation_quotes",
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("variant_id", sa.Uuid(), nullable=True),
        sa.Column("product_title", sa.String(length=255), nullable=False),
        sa.Column("variant_title", sa.String(length=255), nullable=False),
        sa.Column("sku", sa.String(length=128), nullable=False),
        sa.Column("price_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="USD", nullable=False),
        sa.Column(
            "attributes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("category", personalisation_category, nullable=False),
        sa.Column("note", sa.String(length=300), nullable=False),
        sa.Column("status", quote_status, server_default="pending", nullable=False),
        sa.Column("admin_notes", sa.Text(), nullable=True),
        sa.Column("decline_reason", quote_decline_reason, nullable=True),
        sa.Column("customer_message", sa.String(length=500), nullable=True),
        sa.Column("handled_by", sa.Uuid(), nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_personalisation_quotes_customer_id_customers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_personalisation_quotes_product_id_products"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["variant_id"],
            ["variants.id"],
            name=op.f("fk_personalisation_quotes_variant_id_variants"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["handled_by"],
            ["admins.id"],
            name=op.f("fk_personalisation_quotes_handled_by_admins"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_personalisation_quotes")),
    )
    op.create_index(
        op.f("ix_personalisation_quotes_customer_id"),
        "personalisation_quotes",
        ["customer_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_personalisation_quotes_product_id"),
        "personalisation_quotes",
        ["product_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_personalisation_quotes_variant_id"),
        "personalisation_quotes",
        ["variant_id"],
        unique=False,
    )
    op.create_index(
        "uq_personalisation_quotes_pending",
        "personalisation_quotes",
        ["customer_id", "variant_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        op.f("ix_personalisation_quotes_status"), "personalisation_quotes", ["status"], unique=False
    )
    op.create_index(
        "ix_personalisation_quotes_status_created_at",
        "personalisation_quotes",
        ["status", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_personalisation_quotes_customer_status",
        "personalisation_quotes",
        ["customer_id", "status"],
        unique=False,
    )

    op.create_table(
        "bulk_quotes",
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("product_title", sa.String(length=255), nullable=False),
        sa.Column("product_slug", sa.String(length=255), nullable=False),
        sa.Column("base_price_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="USD", nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("target_delivery_date", sa.Date(), nullable=True),
        sa.Column("destination_country", sa.String(length=2), nullable=False),
        sa.Column("breakdown_notes", sa.Text(), nullable=False),
        sa.Column("status", quote_status, server_default="pending", nullable=False),
        sa.Column("admin_notes", sa.Text(), nullable=True),
        sa.Column("decline_reason", quote_decline_reason, nullable=True),
        sa.Column("customer_message", sa.String(length=500), nullable=True),
        sa.Column("handled_by", sa.Uuid(), nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.CheckConstraint("quantity >= 20", name="ck_bulk_quotes_quantity_min_20"),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.id"],
            name=op.f("fk_bulk_quotes_customer_id_customers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_bulk_quotes_product_id_products"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["handled_by"],
            ["admins.id"],
            name=op.f("fk_bulk_quotes_handled_by_admins"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bulk_quotes")),
    )
    op.create_index(
        op.f("ix_bulk_quotes_customer_id"), "bulk_quotes", ["customer_id"], unique=False
    )
    op.create_index(op.f("ix_bulk_quotes_product_id"), "bulk_quotes", ["product_id"], unique=False)
    op.create_index(op.f("ix_bulk_quotes_status"), "bulk_quotes", ["status"], unique=False)
    op.create_index(
        "ix_bulk_quotes_status_created_at", "bulk_quotes", ["status", "created_at"], unique=False
    )
    op.create_index(
        "ix_bulk_quotes_customer_status", "bulk_quotes", ["customer_id", "status"], unique=False
    )
    op.create_index(
        "uq_bulk_quotes_pending",
        "bulk_quotes",
        ["customer_id", "product_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index("uq_bulk_quotes_pending", table_name="bulk_quotes", if_exists=True)
    op.drop_index("ix_bulk_quotes_customer_status", table_name="bulk_quotes", if_exists=True)
    op.drop_index("ix_bulk_quotes_status_created_at", table_name="bulk_quotes", if_exists=True)
    op.drop_index(op.f("ix_bulk_quotes_status"), table_name="bulk_quotes", if_exists=True)
    op.drop_index(op.f("ix_bulk_quotes_product_id"), table_name="bulk_quotes", if_exists=True)
    op.drop_index(op.f("ix_bulk_quotes_customer_id"), table_name="bulk_quotes", if_exists=True)
    op.drop_table("bulk_quotes")

    op.drop_index(
        "uq_personalisation_quotes_pending", table_name="personalisation_quotes", if_exists=True
    )
    op.drop_index(
        "ix_personalisation_quotes_customer_status",
        table_name="personalisation_quotes",
        if_exists=True,
    )
    op.drop_index(
        "ix_personalisation_quotes_status_created_at",
        table_name="personalisation_quotes",
        if_exists=True,
    )
    op.drop_index(
        op.f("ix_personalisation_quotes_status"),
        table_name="personalisation_quotes",
        if_exists=True,
    )
    op.drop_index(
        op.f("ix_personalisation_quotes_variant_id"),
        table_name="personalisation_quotes",
        if_exists=True,
    )
    op.drop_index(
        op.f("ix_personalisation_quotes_product_id"),
        table_name="personalisation_quotes",
        if_exists=True,
    )
    op.drop_index(
        op.f("ix_personalisation_quotes_customer_id"),
        table_name="personalisation_quotes",
        if_exists=True,
    )
    op.drop_table("personalisation_quotes")

    bind = op.get_bind()
    postgresql.ENUM(name="quote_decline_reason").drop(bind, checkfirst=True)
    postgresql.ENUM(name="personalisation_category").drop(bind, checkfirst=True)
    postgresql.ENUM(name="quote_status").drop(bind, checkfirst=True)
