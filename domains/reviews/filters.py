"""Automatic checks that flag a review for a person. They annotate, they never reject: a flagged
review waits in the queue like any other, with the reasons beside it.

Text is normalised (NFKC, casefolded, zero-width and control characters removed) before matching,
so a link written as `exa\u200bmple.com` or in fullwidth letters is still seen.
"""

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

BLOCKED_TERMS_FILE = (
    Path(__file__).resolve().parent.parent.parent / "shared" / "data" / "blocked_terms.txt"
)

_LINK = re.compile(
    r"(https?://|www\.|\b[a-z0-9-]{2,}\.(com|net|org|io|co|shop|store|xyz|info|biz|ru|cn|tk|ly|me|site|online|top)\b)"
)
_EMAIL = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}")
_PHONE = re.compile(r"(?<!\d)\+?\d[\d\s().-]{7,}\d(?!\d)")
_REPEATS = re.compile(r"(.)\1{9,}")


def normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in folded if unicodedata.category(c) not in ("Cf", "Cc") or c in "\n\t ")


@lru_cache(maxsize=1)
def _blocked() -> re.Pattern[str] | None:
    try:
        lines = BLOCKED_TERMS_FILE.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    terms = [normalize(ln.strip()) for ln in lines if ln.strip() and not ln.startswith("#")]
    if not terms:
        return None
    return re.compile(r"(?<!\w)(" + "|".join(re.escape(t) for t in terms) + r")(?!\w)")


def flag_reasons(*texts: str | None) -> list[str]:
    """Sorted reasons a person should look at this review; empty when nothing stands out."""
    joined = "\n".join(t for t in texts if t)
    seen = normalize(joined)
    reasons: set[str] = set()
    if _LINK.search(seen):
        reasons.add("contains_link")
    if _EMAIL.search(seen) or _PHONE.search(seen):
        reasons.add("contains_contact_info")
    pattern = _blocked()
    if pattern is not None and pattern.search(seen):
        reasons.add("blocked_term")
    if _REPEATS.search(seen):
        reasons.add("repeated_characters")
    letters = [c for c in joined if c.isalpha()]
    if len(letters) >= 20 and sum(c.isupper() for c in letters) / len(letters) > 0.7:
        reasons.add("shouting")
    return sorted(reasons)
