#!/usr/bin/env bash
# Run the live Flutterwave v4 SANDBOX check locally (never in CI).
#
#   cp .env.example .env      # then fill the FLUTTERWAVE_SANDBOX_* values (the redirect URL is optional)
#   ./scripts/run_flutterwave_sandbox.sh
#
# Needs network access to developersandbox-api.flutterwave.com and idp.flutterwave.com.
# Reads .env (gitignored). Writes scrubbed provider responses to .flutterwave_raw/ (gitignored).
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  echo "No .env found. Run: cp .env.example .env  and fill in the FLUTTERWAVE_SANDBOX_* values." >&2
  exit 3
fi

missing=()
for var in FLUTTERWAVE_SANDBOX_CLIENT_ID FLUTTERWAVE_SANDBOX_CLIENT_SECRET \
           FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS FLUTTERWAVE_SANDBOX_WEBHOOK_SECRET; do
  value="$(grep -E "^${var}=" .env | tail -n1 | cut -d= -f2- | tr -d "\"'[:space:]" || true)"
  [ -n "$value" ] || missing+=("$var")
done
if [ "${#missing[@]}" -gt 0 ]; then
  echo "Empty in .env: ${missing[*]}" >&2
  exit 3
fi

if [ ! -x .venv/bin/python ]; then
  echo "Creating .venv and installing dependencies (first run only)..."
  python3 -m venv .venv
  .venv/bin/pip install -q -e .
fi

echo "Running the Flutterwave sandbox check (credentials are read from .env and never printed)..."
set +e
.venv/bin/python scripts/verify_flutterwave_sandbox.py
code=$?
set -e

if [ -d .flutterwave_raw ]; then
  echo
  echo "Scrubbed provider responses saved in .flutterwave_raw/ (gitignored). Share those files, not .env."
fi
if [ "$code" -eq 0 ]; then
  echo "All sandbox checks passed. Rotate the sandbox keys in the Flutterwave dashboard if they were ever shared."
fi
exit "$code"
