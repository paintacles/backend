"""Cleaning for free text a customer types and someone else later reads.

Control and format characters are removed (bidi overrides, zero-width marks, NUL, escape
sequences) so the text cannot disguise itself or break a template, a log line or a card.
Escaping for the output (HTML, email) is still the job of whatever renders it.
"""

import re
import unicodedata

# Format characters that emoji sequences need; every other Cf character is dropped.
_KEEP_FORMAT = {"‍", "️"}
_BLANK_RUNS = re.compile(r"\n{3,}")


def clean_text(value: str, *, multiline: bool = False) -> str:
    """NFC, no control or format characters, trimmed. With `multiline`, line breaks are kept
    (at most one blank line in a row); otherwise every line break becomes a space."""
    text = unicodedata.normalize("NFC", value).replace("\r\n", "\n").replace("\r", "\n")
    kept: list[str] = []
    for ch in text:
        if ch == "\n":
            kept.append("\n" if multiline else " ")
        elif ch in _KEEP_FORMAT:
            kept.append(ch)
        elif unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"):
            continue
        else:
            kept.append(ch)
    cleaned = "".join(kept)
    if multiline:
        cleaned = "\n".join(line.strip() for line in cleaned.split("\n"))
        cleaned = _BLANK_RUNS.sub("\n\n", cleaned)
    else:
        cleaned = re.sub(r" {2,}", " ", cleaned)
    return cleaned.strip()
