"""`core/env_file.py`: fill gaps, never override, and never run where it could surprise.

The loader is the one place `.env` is read (core.config calls it before resolving anything, and
alembic calls it explicitly). These tests pin the two promises that keep deployments unchanged:
an existing variable always wins, and production never opens the file.
"""

from pathlib import Path

import pytest

from core.env_file import load_env_file


def test_missing_file_leaves_the_environment_alone(tmp_path: Path) -> None:
    env = {"ENV": "local"}
    assert load_env_file(env, tmp_path / ".env") is False
    assert env == {"ENV": "local"}


def test_it_fills_only_the_variables_the_environment_lacks(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text(
        """# a comment

ENV=local
FROM_FILE=value
export EXPORTED=value
ALREADY_SET=from-file
QUOTED='a # b'
DOUBLE="a # b"
TRAILING=value # note
EMPTY=
NOT A KEY=ignored
NO_EQUALS
""",
        encoding="utf-8",
    )
    env = {"ALREADY_SET": "from-environment"}

    assert load_env_file(env, path) is True
    assert env["ALREADY_SET"] == "from-environment"
    assert env["ENV"] == "local"
    assert env["FROM_FILE"] == "value"
    assert env["EXPORTED"] == "value"
    assert env["QUOTED"] == "a # b"
    assert env["DOUBLE"] == "a # b"
    assert env["TRAILING"] == "value"
    assert env["EMPTY"] == ""
    assert "NOT A KEY" not in env
    assert "NO_EQUALS" not in env


def test_a_byte_order_mark_does_not_hide_the_first_variable(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_bytes(b"\xef\xbb\xbfFIRST=value\n")
    env: dict[str, str] = {}

    assert load_env_file(env, path) is True
    assert env == {"FIRST": "value"}


@pytest.mark.parametrize("value", ["production", "prod", " Production ", "PROD"])
def test_production_never_reads_the_file(tmp_path: Path, value: str) -> None:
    path = tmp_path / ".env"
    path.write_text("FROM_FILE=value\n", encoding="utf-8")
    env = {"ENV": value}

    assert load_env_file(env, path) is False
    assert "FROM_FILE" not in env


@pytest.mark.parametrize("value", ["0", "false", "NO", "off", " Off "])
def test_the_switch_ignores_the_file(tmp_path: Path, value: str) -> None:
    path = tmp_path / ".env"
    path.write_text("FROM_FILE=value\n", encoding="utf-8")
    env = {"PAINT_DOTENV": value}

    assert load_env_file(env, path) is False
    assert "FROM_FILE" not in env
