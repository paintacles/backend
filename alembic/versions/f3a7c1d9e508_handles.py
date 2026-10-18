"""handles: an immutable uid on products and collections; slugs become plain words

Revision ID: f3a7c1d9e508
Revises: e92b4d6a8c31
Create Date: 2026-10-18 15:00:00.000000

"""
import secrets
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'f3a7c1d9e508'
down_revision: str | Sequence[str] | None = 'e92b4d6a8c31'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ('products', 'collections')
# Same alphabet and shape as shared.handles (copied so the migration never changes with it).
DIGITS = '23456789'
LETTERS = 'abcdefghjkmnpqrstuvwxyz'


def _uid() -> str:
    while True:
        uid = ''.join(secrets.choice(DIGITS + LETTERS) for _ in range(8))
        if any(c in DIGITS for c in uid) and any(c in LETTERS for c in uid):
            return uid


def upgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        op.add_column(table, sa.Column('uid', sa.String(length=8), nullable=True))
        ids = [row[0] for row in bind.execute(sa.text(f'SELECT id FROM {table}'))]
        used: set[str] = set()
        rows = []
        for row_id in ids:
            uid = _uid()
            while uid in used:
                uid = _uid()
            used.add(uid)
            rows.append({'id': row_id, 'uid': uid})
        if rows:
            bind.execute(sa.text(f'UPDATE {table} SET uid = :uid WHERE id = :id'), rows)
        op.alter_column(table, 'uid', nullable=False)
        op.create_unique_constraint(op.f(f'uq_{table}_uid'), table, ['uid'])
        op.drop_index(op.f(f'ix_{table}_slug'), table_name=table)


def downgrade() -> None:
    # Slugs were unique before; restoring that needs them to still be, which renames since
    # this revision may have broken. Refuse rather than fail half way through.
    bind = op.get_bind()
    for table in TABLES:
        dupes = bind.execute(
            sa.text(f'SELECT slug FROM {table} GROUP BY slug HAVING count(*) > 1 LIMIT 1')
        ).first()
        if dupes:
            raise RuntimeError(f'cannot downgrade: {table} has duplicate slug {dupes[0]!r}')
    for table in TABLES:
        op.create_index(op.f(f'ix_{table}_slug'), table, ['slug'], unique=True)
        op.drop_constraint(op.f(f'uq_{table}_uid'), table, type_='unique')
        op.drop_column(table, 'uid')
