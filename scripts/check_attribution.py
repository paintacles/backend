#!/usr/bin/env python3
"""Refuse a commit made under an AI identity or carrying AI attribution.

Commits in this repo carry the owner's name and no AI attribution. `.claude/settings.json` sets
`attribution` to empty, but that only stops the lines Claude Code adds by itself: it cannot stop
an agent from typing a trailer or from committing under whatever identity git defaults to. This
check runs as the `commit-msg` git hook (installed by `scripts/install-commit-guard.sh`), so a
bad commit is refused before it exists, not flagged after it is pushed.

    python3 scripts/check_attribution.py --message <file>   a commit message about to be written
    python3 scripts/check_attribution.py --range <a>..<b>   every commit in a range (an audit)

The frontend repo has the same rules in `scripts/check-attribution.mjs`. Change both together.
Standard library only, so it runs before any dependency is installed.
"""

import re
import subprocess
import sys

BANNED_LINES = [
    (
        re.compile(r"^\s*Claude-Session:", re.IGNORECASE | re.MULTILINE),
        'a "Claude-Session:" trailer',
    ),
    (
        re.compile(r"^\s*Co-Authored-By:.*(claude|anthropic)", re.IGNORECASE | re.MULTILINE),
        'a Claude "Co-Authored-By:" trailer',
    ),
    (re.compile(r"claude\.ai/code/session_", re.IGNORECASE), "a claude.ai session link"),
    (
        re.compile(r"Generated (with|by) \[?Claude Code", re.IGNORECASE),
        'a "Generated with/by Claude Code" line',
    ),
]


def text_problems(text: str) -> list[str]:
    return [f"contains {what}" for pattern, what in BANNED_LINES if pattern.search(text)]


def without_git_comments(text: str) -> str:
    """Git drops `#` lines from a message being written, so they cannot leak into history."""
    return "\n".join(line for line in text.split("\n") if not line.startswith("#"))


def identity_problems(role: str, name: str, email: str) -> list[str]:
    is_bot = name.strip().lower() == "claude" or email.strip().lower().endswith("@anthropic.com")
    return [f'{role} is "{name} <{email}>", not the repo owner'] if is_bot else []


def parse_ident(ident: str) -> tuple[str, str]:
    """A `git var` ident reads "Name <email> 1700000000 +0000"."""
    match = re.match(r"^(.*) <([^>]*)>", ident)
    return (match.group(1), match.group(2)) if match else (ident, "")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def report(label: str, problems: list[str]) -> int:
    for problem in problems:
        print(f"error: {label}: {problem}", file=sys.stderr)
    return len(problems)


def check_message(path: str) -> int:
    with open(path, encoding="utf-8") as handle:
        failures = report("commit message", text_problems(without_git_comments(handle.read())))
    for role in ("author", "committer"):
        name, email = parse_ident(git("var", f"GIT_{role.upper()}_IDENT").strip())
        failures += report("commit", identity_problems(role, name, email))
    return failures


def check_range(revs: str) -> int:
    failures = 0
    log = git("log", "--format=%H%x00%an%x00%ae%x00%cn%x00%ce%x00%B%x1e", revs)
    for record in log.split("\x1e"):
        parts = record.lstrip("\n").split("\x00")
        if len(parts) < 6 or not parts[0]:
            continue
        sha, an, ae, cn, ce, body = parts[:6]
        failures += report(
            sha[:7],
            [
                *identity_problems("author", an, ae),
                *identity_problems("committer", cn, ce),
                *text_problems(body),
            ],
        )
    return failures


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("--message", "--range"):
        print(__doc__, file=sys.stderr)
        return 2
    mode, value = argv
    failures = check_message(value) if mode == "--message" else check_range(value)
    if failures:
        print(
            "Commit refused: author as the repo owner and leave out AI attribution. "
            "Run scripts/install-commit-guard.sh to set the identity.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
