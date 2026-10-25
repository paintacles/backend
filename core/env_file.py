"""Read `.env` into the process environment (stdlib only).

Every entrypoint — the API, the task worker, alembic, the scripts — reaches settings through
``core.config``, which calls :func:`load_env_file` before it reads a single variable. That is the
one place the file needs loading, so a bare ``uv run uvicorn main:app`` in a fresh terminal sees
the same values as a shell that exported them.

Precedence is deliberate. The file only fills gaps: a variable the platform (Vercel), the shell
or the test harness already set is never overwritten. And when ``ENV`` is production the file is
not even opened, so a stray `.env` on a production host cannot change what was deployed.
"""

import os
from collections.abc import MutableMapping
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"

# Spellings that mean production (see _ENV_ALIASES in core/config.py). Repeated here because
# this module runs before core.config can be imported, and importing it would be circular.
_PRODUCTION = frozenset({"production", "prod"})
_OFF = frozenset({"0", "false", "no", "off"})


def load_env_file(
    environ: MutableMapping[str, str] | None = None,
    path: str | os.PathLike[str] | None = None,
) -> bool:
    """Fill unset variables from `path` (default: `.env` beside the project). True if read.

    Parsing follows dotenv conventions: an optional leading `export `, matching quotes
    stripped, otherwise an unquoted trailing ` #...` treated as a comment. Values are
    secrets; nothing here is ever printed or logged.
    """
    env = os.environ if environ is None else environ
    if (env.get("PAINT_DOTENV") or "").strip().lower() in _OFF:
        return False
    if (env.get("ENV") or "").strip().lower() in _PRODUCTION:
        return False

    file = Path(path) if path is not None else DEFAULT_ENV_PATH
    try:
        lines = file.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return False

    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ")
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key or any(ch.isspace() for ch in key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        else:
            comment = value.find(" #")
            if comment != -1:
                value = value[:comment].rstrip()
        if key not in env:
            env[key] = value
    return True
