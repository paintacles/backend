"""Public handles: `<slug>-<uid>`, as in `/products/blue-mug-k3x9q2m7`.

The uid is the identity: short, random, minted once and never edited. The slug in front of
it is only words for people and search engines, so it can change freely and an old link still
lands on the right page. A handle with a missing or unknown uid is a 404 that carries the
slug's words as a ready-made search, so a visitor with a half-remembered link still gets
somewhere useful.
"""

import re
import secrets

# No 0/1/i/l/o, so a uid read aloud or printed on a receipt survives being retyped.
DIGITS = "23456789"
LETTERS = "abcdefghjkmnpqrstuvwxyz"
ALPHABET = DIGITS + LETTERS
UID_LENGTH = 8  # 31^8 is about 8.5e11 ids

_UID_AT_END = re.compile(rf"(?:^|-)([{ALPHABET}]{{{UID_LENGTH}}})$")
# A last word that looks like someone's attempt at a uid (letters mixed with digits).
_UID_LOOKING = re.compile(r"^(?=.*[0-9])(?=.*[a-z])[a-z0-9]{6,10}$")
SEARCH_QUERY_MAX = 100


def _is_uid(text: str) -> bool:
    return any(c in DIGITS for c in text) and any(c in LETTERS for c in text)


def new_uid() -> str:
    """A fresh uid with at least one digit and one letter, so an ordinary word that happens
    to be eight letters long can never be mistaken for one."""
    while True:
        uid = "".join(secrets.choice(ALPHABET) for _ in range(UID_LENGTH))
        if _is_uid(uid):
            return uid


def make_handle(slug: str, uid: str) -> str:
    return f"{slug}-{uid}"


def parse_uid(handle: str) -> str | None:
    """The uid at the end of a handle, or None when there is not one."""
    match = _UID_AT_END.search(handle.strip().lower())
    return match.group(1) if match and _is_uid(match.group(1)) else None


def slug_part(handle: str) -> str:
    """The words in front of the uid (the whole handle when it has no uid)."""
    handle = handle.strip().lower()
    match = _UID_AT_END.search(handle)
    return handle[: match.start()] if match and _is_uid(match.group(1)) else handle


def search_query(handle: str) -> str | None:
    """What to search for when a handle does not resolve: its words, without the uid or
    whatever looks like a mistyped one. None when nothing is left."""
    words = [w for w in re.split(r"[^a-z0-9]+", handle.strip().lower()) if w]
    if words and _UID_LOOKING.match(words[-1]):
        words.pop()
    text = " ".join(words)[:SEARCH_QUERY_MAX].strip()
    return text or None
