"""product search: full-text and trigram columns, anonymous search term counts

Revision ID: d81a3c5e7f20
Revises: c77b6fc56120
Create Date: 2026-10-18 09:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

from domains.catalog import search_index

revision: str = 'd81a3c5e7f20'
down_revision: str | Sequence[str] | None = 'c77b6fc56120'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Hand-written part: the generated columns, extensions and GIN indexes exist only on
    # PostgreSQL and are not on the ORM model, so autogenerate cannot produce them. Adding a
    # stored generated column rewrites the products table once (a short lock; the catalog is
    # small). pg_trgm and unaccent are trusted extensions: a database owner may create them.
    search_index.install(op.get_bind())
    op.create_table('search_terms',
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('term', sa.String(length=64), nullable=False),
    sa.Column('searches', sa.Integer(), nullable=False),
    sa.Column('zero_results', sa.Integer(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_search_terms')),
    sa.UniqueConstraint('day', 'term', name='uq_search_terms_day_term')
    )
    op.create_index(op.f('ix_search_terms_day'), 'search_terms', ['day'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_search_terms_day'), table_name='search_terms')
    op.drop_table('search_terms')
    search_index.uninstall(op.get_bind())
