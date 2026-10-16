"""order_snapshot_phone

Order address snapshots keep the recipient phone encrypted: shipping_address.phone becomes
shipping_address.phone_enc. Batched and rerunnable. Downgrade restores the plaintext key and
needs the same keys.

Revision ID: d6a4f3b52e7a
Revises: c5f3e2a41d69
Create Date: 2026-10-16 13:00:00.000000

"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'd6a4f3b52e7a'
down_revision: str | Sequence[str] | None = 'c5f3e2a41d69'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


import json

from core.crypto import decrypt_field, encrypt_field

_BATCH = 500
_LABEL = 'order.shipping_phone'
_SET = sa.text("UPDATE orders SET shipping_address = CAST(:v AS jsonb) WHERE id = :id")


def _convert(src_key: str, dst_key: str, fn) -> None:
    bind = op.get_bind()
    while True:
        rows = bind.execute(
            sa.text(
                f"SELECT id, shipping_address FROM orders WHERE shipping_address ? '{src_key}' LIMIT :n"
            ),
            {"n": _BATCH},
        ).all()
        if not rows:
            return
        for row in rows:
            data = dict(row.shipping_address)
            value = data.pop(src_key)
            if value:
                data[dst_key] = fn(value, _LABEL)
            bind.execute(_SET, {"v": json.dumps(data), "id": row.id})


def upgrade() -> None:
    _convert('phone', 'phone_enc', encrypt_field)


def downgrade() -> None:
    _convert('phone_enc', 'phone', decrypt_field)
