"""Create the first admin owner, or recover an admin who is locked out.

There is no signup and no invitation without an existing admin, so the first owner is created
here, by someone with access to the database. Everyone after that is invited from the console.

Usage (DATABASE_URL, SECRET_KEY and PII_ENCRYPTION_KEYS must be set, as for the app; missing ones
are read from the .env at the repository root, and a variable already in the environment wins):

    .venv/bin/python scripts/create_first_admin.py
        in a terminal, asks for the email, name and password (14+ characters) and creates the
        owner. --email and --name skip their questions. Sign in with email + password; the
        authenticator is optional and switched on from your profile in the console.
        Set ADMIN_BOOTSTRAP_PASSWORD to skip the prompt (provisioning), and unset it afterwards.

    .venv/bin/python scripts/create_first_admin.py --email you@example.com --name "Your Name"
        the same without the email and name questions; still asks for the password.

    .venv/bin/python scripts/create_first_admin.py --reset-mfa you@example.com
        switches off the authenticator of an admin who lost theirs (signs them out); they sign
        in with their password and can set it up again from their profile

    .venv/bin/python scripts/create_first_admin.py --unlock you@example.com
        clears a lockout after too many wrong passwords

It refuses to create a first owner when any admin already exists.
"""

import argparse
import asyncio
import getpass
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _load_dotenv(path: str) -> None:
    """Fill missing variables from .env (never overriding the real environment, never printed)."""
    try:
        with open(path) as fh:
            for line in fh:
                line = line.strip().removeprefix("export ")
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    except FileNotFoundError:
        pass


# Before the imports below: core.config reads the environment once, when it is imported.
_load_dotenv(os.path.join(ROOT, ".env"))

from core.db import async_session_factory
from domains.admin import bootstrap


def _show_created(admin) -> None:
    print()
    print(f"Owner created: {admin.email}")
    print("Sign in to the console with your email and password.")
    print("The authenticator is optional: switch it on from your profile once you are in.")


def _show_reset(admin) -> None:
    print(f"Authenticator switched off for {admin.email}; their sessions have ended.")
    print("They sign in with their password and can set it up again from their profile.")


def _password() -> str:
    preset = os.getenv("ADMIN_BOOTSTRAP_PASSWORD")
    if preset:
        return preset
    first = getpass.getpass("Password (14+ characters): ")
    if first != getpass.getpass("Repeat password: "):
        raise bootstrap.BootstrapError("the passwords do not match")
    return first


def _ask(label: str, given: str | None) -> str:
    """The flag's value, else a question. Without a terminal there is nobody to ask."""
    if given:
        return given
    if not sys.stdin.isatty():
        raise bootstrap.BootstrapError(
            "give --email and --name (or --reset-mfa / --unlock), or run it in a terminal"
        )
    return input(f"{label}: ").strip()


async def run(args: argparse.Namespace) -> None:
    creating = not (args.reset_mfa or args.unlock)
    email = _ask("Email", args.email) if creating else ""
    name = _ask("Name", args.name) if creating else ""
    async with async_session_factory() as db:
        if args.reset_mfa:
            _show_reset(await bootstrap.reset_mfa(db, args.reset_mfa))
        elif args.unlock:
            await bootstrap.unlock(db, args.unlock)
            print(f"Unlocked {args.unlock}.")
        else:
            _show_created(await bootstrap.create_first_owner(db, email, name, _password()))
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
