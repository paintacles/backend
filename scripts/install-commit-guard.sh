#!/bin/sh
# Makes this clone refuse commits made under an AI identity or carrying AI attribution.
#
# Run by Claude Code at every session start (`.claude/settings.json`), and by hand after a fresh
# clone. Safe to run again: it changes nothing that is already right.
#
#   1. Identity. A cloud session's git defaults to "Claude <noreply@anthropic.com>" and the
#      GIT_AUTHOR_* values in `.claude/settings.json` do not always reach the shell, so commits
#      were landing under that name. If the current identity is missing or an AI one, set the
#      owner's from that same settings file, in this clone only (never --global).
#   2. Guard. Install a `commit-msg` hook that runs scripts/check_attribution.py, which refuses a
#      commit whose author, committer or message is AI. A hook already installed by something else
#      is left alone and reported.
set -eu

root=$(git rev-parse --show-toplevel)
cd "$root"

name=$(git config user.name 2>/dev/null || true)
email=$(git config user.email 2>/dev/null || true)
lower_name=$(printf '%s' "$name" | tr '[:upper:]' '[:lower:]')
lower_email=$(printf '%s' "$email" | tr '[:upper:]' '[:lower:]')

needs_owner=0
[ -z "$name" ] && needs_owner=1
[ -z "$email" ] && needs_owner=1
[ "$lower_name" = "claude" ] && needs_owner=1
case "$lower_email" in *@anthropic.com) needs_owner=1 ;; esac

if [ "$needs_owner" = 1 ]; then
	owner=$(python3 - <<'PY' 2>/dev/null || true
import json
env = json.load(open(".claude/settings.json"))["env"]
print(env["GIT_AUTHOR_NAME"])
print(env["GIT_AUTHOR_EMAIL"])
PY
)
	owner_name=$(printf '%s\n' "$owner" | sed -n 1p)
	owner_email=$(printf '%s\n' "$owner" | sed -n 2p)
	if [ -n "$owner_name" ] && [ -n "$owner_email" ]; then
		git config user.name "$owner_name"
		git config user.email "$owner_email"
		echo "commit guard: set this clone's git identity to $owner_name"
	else
		echo "commit guard: no owner identity in .claude/settings.json; set user.name and user.email" >&2
	fi
fi

hooks=$(git rev-parse --git-path hooks)
shim="$hooks/commit-msg"
mkdir -p "$hooks"
if [ ! -e "$shim" ] || grep -q 'check_attribution' "$shim"; then
	# The checker lives in the working tree, so a checkout that predates it (an old branch, or a
	# rebase replaying the commits before it was added) has nothing to run. Say so and let the
	# commit through rather than block every commit on that checkout.
	cat >"$shim" <<'SHIM'
#!/bin/sh
if [ ! -f scripts/check_attribution.py ]; then
	echo "commit guard: scripts/check_attribution.py is not in this checkout; not checking" >&2
	exit 0
fi
exec python3 scripts/check_attribution.py --message "$1"
SHIM
	chmod +x "$shim"
else
	echo "commit guard: $shim already exists and is not ours; not replaced" >&2
fi
