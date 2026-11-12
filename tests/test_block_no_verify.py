"""The Claude Code hook that refuses `git commit --no-verify`.

Drives the real script the way Claude Code does: the tool call as JSON on stdin, exit code 2 and a
message on stderr to refuse. The frontend repo has the same script and a fuller table of cases in
src/lib/tooling/block-no-verify.spec.ts; this keeps the backend copy honest.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "block-no-verify.mjs"


def run(command: str | None = None, *, raw: str | None = None, tool: str = "Bash"):
    stdin = (
        raw
        if raw is not None
        else json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    )
    return subprocess.run(
        ["node", str(SCRIPT)], input=stdin, capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize(
    "command",
    [
        "git commit --no-verify -m x",
        "git commit -n -m x",
        "git commit -anm x",
        "git commit --no-ver -m x",
        "git -C /repo commit --no-verify",
        "git -c core.hooksPath=/dev/null commit -m x",
        "cd repo && git commit -n",
        "sudo git commit --no-verify",
        "bash -c 'git commit --no-verify -m x'",
        "echo $(git commit -n)",
    ],
)
def test_a_bypass_is_refused_with_a_message_the_model_can_act_on(command):
    result = run(command)
    assert result.returncode == 2
    assert result.stderr.startswith("Blocked: ")
    assert "commit" in result.stderr


@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "fix --no-verify docs"',
        "git commit -m n",
        "git commit -am 'msg'",
        "git commit --amend --no-edit",
        "git commit -F - <<EOF\nmentions --no-verify and -n\nEOF",
        "cat > notes.md <<EOF\ngit commit --no-verify\nEOF",
        "git push --no-verify",
        "git status",
    ],
)
def test_ordinary_commands_are_left_alone(command):
    result = run(command)
    assert result.returncode == 0
    assert result.stderr == ""


@pytest.mark.parametrize(
    "stdin",
    [
        json.dumps({"tool_name": "Edit", "tool_input": {"command": "git commit -n"}}),
        json.dumps({"tool_name": "Bash", "tool_input": {}}),
        "not json",
        "",
    ],
    ids=["another tool", "no command", "not json", "empty"],
)
def test_input_it_cannot_read_never_blocks_a_session(stdin):
    assert run(raw=stdin).returncode == 0


def test_the_settings_entry_runs_the_script_and_refuses_a_bypass():
    """Run the configured command string as Claude Code does, so a broken path or quoting in
    .claude/settings.json is caught here and not discovered when a bypass goes through."""
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
    entries = [e for e in settings["hooks"]["PreToolUse"] if e["matcher"] == "Bash"]
    assert len(entries) == 1
    command = entries[0]["hooks"][0]["command"]
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)}
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -n -m x"}})
    result = subprocess.run(
        command, shell=True, input=payload, capture_output=True, text=True, env=env, check=False
    )
    assert result.returncode == 2
