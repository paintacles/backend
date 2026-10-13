#!/bin/bash
# Autogenerate wrapper. Repairs two recurring alembic behaviors:
# 1. postgresql.JSONB(astext_type=Text()) renders without importing Text.
# 2. The order_events.kind enum alter reappears on SQLite (VARCHAR vs Enum
#    render drift). The PAYMENT_FAILED value is owned by the payments
#    revision, so the redundant pair is stripped here.
set -e
.venv/bin/alembic revision --autogenerate -m "$1"
latest=$(ls -t alembic/versions/*.py | head -1)
if grep -q "Text()" "$latest" && ! grep -q "^from sqlalchemy import Text" "$latest"; then
  sed -i 's/^import sqlalchemy as sa$/import sqlalchemy as sa\nfrom sqlalchemy import Text/' "$latest"
  echo "patched Text import in $latest"
fi
/usr/bin/python3.14 - "$latest" <<'EOF'
import re
import sys

path = sys.argv[1]
text = open(path).read()
upgrade_block = re.compile(
    r"    op\.alter_column\('order_events', 'kind',\n"
    r"               existing_type=sa\.VARCHAR\(length=10\),\n"
    r"               type_=sa\.Enum\([^)]*name='order_event_kind'\),\n"
    r"               existing_nullable=False\)\n"
)
downgrade_block = re.compile(
    r"    op\.alter_column\('order_events', 'kind',\n"
    r"               existing_type=sa\.Enum\([^)]*name='order_event_kind'\),\n"
    r"               type_=sa\.VARCHAR\(length=10\),\n"
    r"               existing_nullable=False\)\n"
)
stripped, n1 = upgrade_block.subn(
    "    # NOTE: order_events.kind enum alter owned by the payments revision — stripped.\n", text
)
stripped, n2 = downgrade_block.subn("", stripped)
if n1 or n2:
    open(path, "w").write(stripped)
    print(f"stripped {n1 + n2} redundant enum alter(s) in {path}")
if "alter_column('order_events'" in stripped:
    print(f"WARNING: {path} still alters order_events — review manually.")
EOF
