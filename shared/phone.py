"""Phone numbers: one canonical E.164 form everywhere."""

import re

_STRIP = re.compile(r"[\s\-\.\(\)]")
_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def normalize_phone(raw: str) -> str:
    """ "+1 (415) 555-0100" -> "+14155550100". Raises ValueError("invalid_phone")."""
    candidate = _STRIP.sub("", raw or "")
    if not _E164.match(candidate):
        raise ValueError("invalid_phone")
    return candidate
