"""The commit guard refuses AI authorship and AI attribution before a commit exists.

Runs the real installer and the real git hook inside a throwaway repository, with the machine's
git config switched off so nothing from the host leaks into the result.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OWNER = "Victor Alaba"


@pytest.fixture
def repo(tmp_path: Path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / ".claude").mkdir()
    shutil.copy(ROOT / ".claude/settings.json", tmp_path / ".claude/settings.json")
    for name in ("check_attribution.py", "install-commit-guard.sh"):
        shutil.copy(ROOT / "scripts" / name, tmp_path / "scripts" / name)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_AUTHOR", "GIT_COMMITTER"))}
    env |= {
        "HOME": str(tmp_path),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
    }

    def run(*args: str, extra_env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            args,
            check=False,
            cwd=tmp_path,
            env={**env, **(extra_env or {})},
            capture_output=True,
            text=True,
        )

    run("git", "init", "-q", ".")
    # A cloud session's default identity: the one that was landing commits under Claude's name.
    run("git", "config", "user.name", "Claude")
    run("git", "config", "user.email", "noreply@anthropic.com")
    (tmp_path / "f").write_text("x")
    run("git", "add", "f")
    return run


def commit(run, message: str, *flags: str, extra_env: dict | None = None):
    return run("git", "commit", "-q", *flags, "-m", message, extra_env=extra_env)


def install(run):
    return run("sh", "scripts/install-commit-guard.sh")


def test_without_the_hook_a_bot_identity_commits(repo):
    """The control: any refusal below is the guard's doing, not git's."""
    assert commit(repo, "Add thing").returncode == 0


def test_the_installer_swaps_a_bot_identity_for_the_owner_and_installs_the_hook(repo):
    install(repo)
    assert repo("git", "config", "user.name").stdout.strip() == OWNER
    assert commit(repo, "Add thing").returncode == 0
    assert OWNER in repo("git", "log", "-1", "--format=%an %cn").stdout


def test_the_installer_leaves_a_human_identity_alone_and_can_run_twice(repo):
    repo("git", "config", "user.name", "Jane Doe")
    repo("git", "config", "user.email", "jane@example.com")
    assert install(repo).returncode == 0
    assert install(repo).returncode == 0
    assert repo("git", "config", "user.name").stdout.strip() == "Jane Doe"


@pytest.mark.parametrize(
    ("flags", "extra_env"),
    [
        (("-c", "user.name=Claude"), None),
        ((), {"GIT_AUTHOR_EMAIL": "noreply@anthropic.com"}),
        ((), {"GIT_COMMITTER_NAME": "Claude"}),
    ],
    ids=["author name", "author email", "committer name"],
)
def test_an_ai_identity_is_refused(repo, flags, extra_env):
    install(repo)
    result = repo("git", *flags, "commit", "-q", "-m", "Add thing", extra_env=extra_env)
    assert result.returncode != 0
    assert "not the repo owner" in result.stderr


@pytest.mark.parametrize(
    "message",
    [
        "Add thing\n\nCo-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>",
        "Add thing\n\nClaude-Session: https://claude.ai/code/session_01ABC",
        "See https://claude.ai/code/session_01ABC",
        "Add thing\n\nGenerated with [Claude Code](https://claude.com/claude-code)",
    ],
    ids=["co-author", "session trailer", "session link", "generated with"],
)
def test_ai_attribution_in_the_message_is_refused(repo, message):
    install(repo)
    result = commit(repo, message)
    assert result.returncode != 0
    assert "contains" in result.stderr


@pytest.mark.parametrize(
    "message",
    [
        "Document how Claude sessions pick the author",
        "Pair work\n\nCo-Authored-By: Jane Doe <jane@example.com>",
    ],
    ids=["prose that names Claude", "human co-author"],
)
def test_ordinary_messages_are_not_caught(repo, message):
    install(repo)
    assert commit(repo, message).returncode == 0


def test_amend_cannot_slip_an_ai_author_past_the_guard(repo):
    install(repo)
    assert commit(repo, "Add thing").returncode == 0
    result = repo("git", "commit", "-q", "--amend", "--no-edit", "--author=Claude <x@y.z>")
    assert result.returncode != 0


def test_a_checkout_that_predates_the_checker_is_not_blocked(repo):
    """An old branch, or a rebase replaying commits from before the script existed, has no
    checker to run. The hook says so and lets the commit through instead of blocking it."""
    install(repo)
    repo_dir = Path(repo("pwd").stdout.strip())
    (repo_dir / "scripts" / "check_attribution.py").unlink()
    result = commit(repo, "Add thing")
    assert result.returncode == 0
    assert "not checking" in result.stderr
