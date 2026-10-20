"""Generate deployment secrets. Prints `KEY=value` lines to stdout: paste the ones you need
into `.env` (or your host's secret store) yourself. This script never writes files, never
prints existing values, and exits non-zero on pipe breakage.

Usage:
    .venv/bin/python scripts/gen_secrets.py             # SECRET_KEY, TASK_PULL_SECRET, PII_ENCRYPTION_KEYS
    .venv/bin/python scripts/gen_secrets.py --pii-only  # just the PII key
    .venv/bin/python scripts/gen_secrets.py --pii-key-id k2  # a new PII key id, for rotation

PII_ENCRYPTION_KEYS is a comma-separated ring of `id:base64(32 random bytes)`. The FIRST key
encrypts, every key decrypts. To rotate, put the new key in front of the old one
(`k2:...,k1:...`), deploy, and drop `k1` only once no stored value still uses it. Back the key up
somewhere safe: without it the stored phone numbers cannot be read again.
"""

import argparse
import base64
import secrets


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate deployment secrets.")
    parser.add_argument("--pii-only", action="store_true", help="print only PII_ENCRYPTION_KEYS")
    parser.add_argument("--pii-key-id", default="k1", help="id for the new PII key (default k1)")
    args = parser.parse_args()
    if not args.pii_only:
        print(f"SECRET_KEY={secrets.token_hex(32)}")
        print(f"TASK_PULL_SECRET={secrets.token_hex(32)}")
    key = base64.b64encode(secrets.token_bytes(32)).decode()
    print(f"PII_ENCRYPTION_KEYS={args.pii_key_id}:{key}")


if __name__ == "__main__":
    main()
