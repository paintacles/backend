"""Create the first admin owner, or recover an admin who is locked out.

There is no signup and no invitation without an existing admin, so the first owner is created
here, by someone with access to the database. Everyone after that is invited from the console.

Usage (DATABASE_URL, SECRET_KEY and PII_ENCRYPTION_KEYS must be set, as for the app):

    .venv/bin/python scripts/create_first_admin.py --email you@example.com --name "Your Name"
        prompts for a password (14+ characters), then prints the authenticator secret ONCE.
        Add it to an authenticator app, then sign in with email + password + the 6-digit code.
        Set ADMIN_BOOTSTRAP_PASSWORD to skip the prompt (provisioning), and unset it afterwards.

    .venv/bin/python scripts/create_first_admin.py --reset-mfa you@example.com
        a new authenticator secret for an admin who lost theirs (signs them out)

    .venv/bin/python scripts/create_first_admin.py --unlock you@example.com
        clears a lockout after too many wrong passwords

It refuses to create a first owner when any admin already exists.
"""

import argparse
import asyncio
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.db import async_session_factory
from domains.admin import bootstrap


def _show(enrolment) -> None:
    print()
    print(f"Admin:            {enrolment.email}")
    print(f"Authenticator key: {enrolment.totp_secret}")
    print(f"otpauth URI:       {enrolment.otpauth_uri}")
    print()
    print(
        "Add the key (or scan the URI as a QR code) in an authenticator app now: it is not shown again."
    )
    print(
        "Then sign in with email + password + the current 6-digit code; the first code activates the account."
    )


def _password() -> str:
    preset = os.getenv("ADMIN_BOOTSTRAP_PASSWORD")
    if preset:
        return preset
    first = getpass.getpass("Password (14+ characters): ")
    if first != getpass.getpass("Repeat password: "):
        raise bootstrap.BootstrapError("the passwords do not match")
    return first


async def run(args: argparse.Namespace) -> None:
    async with async_session_factory() as db:
        if args.reset_mfa:
            _show(await bootstrap.reset_mfa(db, args.reset_mfa))
        elif args.unlock:
            await bootstrap.unlock(db, args.unlock)
            print(f"Unlocked {args.unlock}.")
        else:
            if not (args.email and args.name):
                raise bootstrap.BootstrapError(
                    "give --email and --name (or --reset-mfa / --unlock)"
                )
            _show(await bootstrap.create_first_owner(db, args.email, args.name, _password()))
        await db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--email")
    parser.add_argument("--name")
    parser.add_argument("--reset-mfa", metavar="EMAIL")
    parser.add_argument("--unlock", metavar="EMAIL")
    try:
        asyncio.run(run(parser.parse_args()))
    except bootstrap.BootstrapError as exc:
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
