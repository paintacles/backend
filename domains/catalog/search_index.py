"""The database objects product search reads, defined once for the migration and for tests.

On PostgreSQL two stored columns on `products` are derived from the product itself, so they
can never drift from it and need no triggers or application upkeep:

- `search_vector`: a weighted full-text document (title A, tags B, description C), stemmed
  with the English configuration and accent-folded. A GIN index serves `@@`.
- `search_text`: the title and tags, lower-cased and accent-folded, for typo tolerance and
  substring matches. A trigram GIN index serves `<%`, LIKE and ILIKE.

Accent folding goes through `immutable_unaccent`: `unaccent()` is only STABLE, and an
expression in a stored column or an index has to be IMMUTABLE. The wrapper pins the
dictionary, which is what makes that safe.

The columns are not mapped on the ORM model (SQLite, the default test database, has no
tsvector). alembic/env.py leaves them and their indexes out of autogenerate.
"""

from sqlalchemy import event
from sqlalchemy.engine import Connection

from domains.catalog.models import Product

GENERATED_COLUMNS = frozenset({"search_vector", "search_text"})
GENERATED_INDEXES = frozenset({"ix_products_search_vector", "ix_products_search_text_trgm"})

# metafields.tags is a JSON array; its text form (["a","b"]) tokenizes to the tags themselves.
_TAGS = "coalesce(metafields->>'tags', '')"
_TAG_WORDS = f"regexp_replace({_TAGS}, '[\\[\\]\"]', ' ', 'g')"

EXTENSIONS = (
    "CREATE EXTENSION IF NOT EXISTS pg_trgm",
    "CREATE EXTENSION IF NOT EXISTS unaccent",
)

FUNCTION = """
CREATE OR REPLACE FUNCTION immutable_unaccent(text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
AS $$ SELECT public.unaccent('public.unaccent'::regdictionary, $1) $$
"""

COLUMNS = (
    f"""
    ALTER TABLE products ADD COLUMN IF NOT EXISTS search_vector tsvector
    GENERATED ALWAYS AS (
        setweight(to_tsvector('english', immutable_unaccent(coalesce(title, ''))), 'A') ||
        setweight(to_tsvector('english', immutable_unaccent({_TAGS})), 'B') ||
        setweight(to_tsvector('english', immutable_unaccent(coalesce(description, ''))), 'C')
    ) STORED
    """,
    f"""
    ALTER TABLE products ADD COLUMN IF NOT EXISTS search_text text
    GENERATED ALWAYS AS (
        lower(immutable_unaccent(coalesce(title, '') || ' ' || {_TAG_WORDS}))
    ) STORED
    """,
)

INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_products_search_vector ON products USING gin (search_vector)",
    (
        "CREATE INDEX IF NOT EXISTS ix_products_search_text_trgm "
        "ON products USING gin (search_text gin_trgm_ops)"
    ),
)


def install(conn: Connection) -> None:
    """Create everything search needs on PostgreSQL. Safe to repeat; a no-op elsewhere."""
    if conn.dialect.name != "postgresql":
        return
    for statement in (*EXTENSIONS, FUNCTION, *COLUMNS, *INDEXES):
        conn.exec_driver_sql(statement)


def uninstall(conn: Connection) -> None:
    """Drop the columns and indexes (the extensions and function are shared, so they stay)."""
    if conn.dialect.name != "postgresql":
        return
    for name in sorted(GENERATED_INDEXES):
        conn.exec_driver_sql(f"DROP INDEX IF EXISTS {name}")
    for name in sorted(GENERATED_COLUMNS):
        conn.exec_driver_sql(f"ALTER TABLE products DROP COLUMN IF EXISTS {name}")


@event.listens_for(Product.__table__, "after_create")
def _install_with_the_table(target, connection, **_kw) -> None:
    """metadata.create_all (the test database) builds the same objects a migration does."""
    install(connection)
