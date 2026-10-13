#!/bin/bash
# Autogenerate wrapper. Works around alembic rendering
# postgresql.JSONB(astext_type=Text()) without importing Text:
# patches the import into the fresh revision when needed.
set -e
.venv/bin/alembic revision --autogenerate -m "$1"
latest=$(ls -t alembic/versions/*.py | head -1)
if grep -q "Text()" "$latest" && ! grep -q "^from sqlalchemy import Text" "$latest"; then
  sed -i 's/^import sqlalchemy as sa$/import sqlalchemy as sa\nfrom sqlalchemy import Text/' "$latest"
  echo "patched Text import in $latest"
fi
if grep -q "alter_column('order_events', 'kind'" "$latest"; then
  echo "NOTE: $latest contains the order_events.kind enum alter."
  echo "The PAYMENT_FAILED value is owned by the payments revision — remove the redundant pair."
fi
