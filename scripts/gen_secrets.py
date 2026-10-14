"""Generate deployment secrets. Prints `KEY=value` lines to stdout — paste
the ones you need into `.env` yourself. This script never writes files,
never prints existing values, and exits non-zero on pipe breakage.

Usage:
    .venv/bin/python scripts/gen_secrets.py
"""

import secrets

if __name__ == "__main__":
    print(f"SECRET_KEY={secrets.token_hex(32)}")
    print(f"TASK_PULL_SECRET={secrets.token_hex(32)}")
