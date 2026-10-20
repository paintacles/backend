""".env.example is the operator's map of the environment: it must list every variable the code
reads, and nothing the code ignores."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "tests", "versions", ".agents", ".claude", ".git", "__pycache__"}

# Every way the code names an environment variable.
READS = [
    r'os\.getenv\(\s*"([A-Z][A-Z0-9_]+)"',
    r'os\.environ\.get\(\s*"([A-Z][A-Z0-9_]+)"',
    r'os\.environ\["([A-Z][A-Z0-9_]+)"\]',
    r'\b(?:env_map|environ|env)\.get\(\s*"([A-Z][A-Z0-9_]+)"',
    r'\bgetenv\(\s*"([A-Z][A-Z0-9_]+)"',
    r'\b_env_(?:int|decimal)\(\s*"([A-Z][A-Z0-9_]+)"',
    r'\b_limit\(\s*"([A-Z][A-Z0-9_]+)"',
    r'\bget\(\s*"([A-Z][A-Z0-9_]+)"\)',
]
# Flutterwave builds its names from the mode: FLUTTERWAVE_<MODE>_<NAME>.
BUILT = {
    f"FLUTTERWAVE_{mode}_{name}"
    for mode in ("SANDBOX", "PRODUCTION")
    for name in ("CLIENT_ID", "CLIENT_SECRET", "ENCRYPTION_KEYS", "WEBHOOK_SECRET")
}
# Read by the harness or the platform, not by us: nothing to document.
NOT_OURS: set[str] = set()


def read_by_the_code() -> set[str]:
    found = set(BUILT)
    for path in ROOT.rglob("*.py"):
        if SKIP_DIRS & set(path.relative_to(ROOT).parts):
            continue
        text = path.read_text()
        for pattern in READS:
            found.update(re.findall(pattern, text))
    return found - NOT_OURS


def documented() -> set[str]:
    text = (ROOT / ".env.example").read_text()
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", text, re.MULTILINE))


def test_every_variable_the_code_reads_is_in_env_example():
    missing = sorted(read_by_the_code() - documented())
    assert missing == [], f"add these to .env.example: {missing}"


def test_env_example_lists_nothing_the_code_ignores():
    stale = sorted(documented() - read_by_the_code())
    assert stale == [], f"nothing reads these; remove them from .env.example: {stale}"


def test_the_production_requirements_in_the_header_match_the_boot_check():
    """The header promises what core/boot.py enforces: every variable it lists must be one the
    boot check names."""
    from core import boot

    header = (ROOT / ".env.example").read_text().split("# --- Core ---")[0]
    promised = set(re.findall(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b", header)) - {"ENV"}
    enforced_source = "".join(
        (ROOT / name).read_text() for name in ("core/boot.py", "core/config.py", "shared/notify.py")
    )
    unenforced = sorted(
        name
        for name in promised
        if name not in enforced_source and not name.startswith("FLUTTERWAVE_")
    )
    assert unenforced == [], f"the header promises checks that do not exist: {unenforced}"
    assert boot.MIN_SECRET_CHARS == 32  # the header says "at least 32 characters"
