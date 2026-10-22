"""scripts/create_first_admin.py asks for what the flags leave out, when a person is there."""

import argparse
import importlib.util
from pathlib import Path

import pytest

from domains.admin import bootstrap

SCRIPT = Path(__file__).parent.parent / "scripts" / "create_first_admin.py"


@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("create_first_admin", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class _Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def commit(self):
            pass

    monkeypatch.setattr(module, "async_session_factory", lambda: _Session())
    monkeypatch.setattr(module, "_show_created", lambda admin: None)
    monkeypatch.setattr(module, "_show_reset", lambda admin: None)
    monkeypatch.setattr(module, "_password", lambda: "a-long-enough-password")
    return module


def _args(**kwargs) -> argparse.Namespace:
    base = {"email": None, "name": None, "reset_mfa": None, "unlock": None}
    return argparse.Namespace(**{**base, **kwargs})


async def test_no_flags_in_a_terminal_asks_for_email_and_name(script, monkeypatch):
    created = {}

    async def _create(db, email, name, password):
        created.update(email=email, name=name, password=password)

    monkeypatch.setattr(script.bootstrap, "create_first_owner", _create)
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: True)
    answers = iter(["owner@example.com", "Ada Lovelace"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    await script.run(_args())
    assert created == {
        "email": "owner@example.com",
        "name": "Ada Lovelace",
        "password": "a-long-enough-password",
    }


async def test_flags_given_are_not_asked_again(script, monkeypatch):
    created = {}

    async def _create(db, email, name, password):
        created.update(email=email, name=name)

    monkeypatch.setattr(script.bootstrap, "create_first_owner", _create)
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": pytest.fail("asked despite the flag"))
    await script.run(_args(email="owner@example.com", name="Ada"))
    assert created == {"email": "owner@example.com", "name": "Ada"}


async def test_no_flags_without_a_terminal_refuses_instead_of_hanging(script, monkeypatch):
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: False)
    with pytest.raises(bootstrap.BootstrapError, match="run it in a terminal"):
        await script.run(_args())


async def test_recovery_flags_never_ask_for_an_email_or_name(script, monkeypatch):
    seen = []

    async def _unlock(db, email):
        seen.append(email)

    monkeypatch.setattr(script.bootstrap, "unlock", _unlock)
    monkeypatch.setattr("builtins.input", lambda prompt="": pytest.fail("asked during unlock"))
    await script.run(_args(unlock="owner@example.com"))
    assert seen == ["owner@example.com"]
