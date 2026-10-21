"""Copy docs/cron/ into a checkout of the cron repo (paintacles/cron), where it is read-only.

    python scripts/sync_cron_docs.py ../cron           # overwrite <cron>/docs/cron/ with ours
    python scripts/sync_cron_docs.py ../cron --check   # exit 1 if the checkout is out of date

The backend owns the folder; see docs/cron/README.md. Files that no longer exist here are removed
from the copy, so it always matches exactly.
"""

import argparse
import shutil
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "docs" / "cron"


def _files(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("cron_repo", type=Path, help="path to a checkout of paintacles/cron")
    parser.add_argument(
        "--check", action="store_true", help="only report whether the copy is current"
    )
    args = parser.parse_args()

    if not (args.cron_repo / ".git").exists():
        print(f"{args.cron_repo} is not a git checkout", file=sys.stderr)
        return 2
    target = args.cron_repo / "docs" / "cron"
    current = _files(target) if target.exists() else {}
    wanted = _files(SOURCE)

    if args.check:
        stale = sorted(
            name for name in current.keys() | wanted.keys() if current.get(name) != wanted.get(name)
        )
        if stale:
            print("docs/cron is out of date in the cron repo: " + ", ".join(stale), file=sys.stderr)
            return 1
        print("docs/cron is up to date")
        return 0

    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(SOURCE, target)
    print(f"copied {len(wanted)} files to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
