"""Cleaning for free text a customer types and someone else later reads.

Control and format characters are removed (bidi overrides, zero-width marks, NUL, escape
sequences) so the text cannot disguise itself or break a template, a log line or a card.
Escaping for the output (HTML, email) is still the job of whatever renders it.
"""

import re
import unicodedata

# Format characters that emoji sequences need; every other Cf character is dropped.
_KEEP_FORMAT = {"\u200d", "\ufe0f"}
# Characters that separate words: turned into a space (or a line break) rather than dropped, so
# text pasted from a phone or a word processor keeps its words apart.
_SPACES = {"\t", "\v", "\f"}
_BREAKS = {"\x85", "\u2028", "\u2029"}
# Tag characters are invisible, so they are kept only where emoji need them: a subdivision flag
# (the black flag, a few tag letters, the cancel tag), e.g. the flag of Scotland. Anywhere else
# they could carry hidden text, and are dropped with the other format characters.
_FLAG = re.compile("(\U0001f3f4[\U000e0020-\U000e007e]{1,7}\U000e007f)")
_BLANK_RUNS = re.compile(r"\n{3,}")


def clean_text(value: str, *, multiline: bool = False) -> str:
    """NFC, no control or format characters, trimmed. With `multiline`, line breaks are kept
    (at most one blank line in a row); otherwise every line break becomes a space."""
    text = unicodedata.normalize("NFC", value).replace("\r\n", "\n").replace("\r", "\n")
    kept: list[str] = []
    # Odd pieces are whole subdivision flags, kept as they are.
    for index, piece in enumerate(_FLAG.split(text)):
        if index % 2:
            kept.append(piece)
            continue
        for ch in piece:
            if ch == "\n" or ch in _BREAKS:
                kept.append("\n" if multiline else " ")
            elif ch in _SPACES:
                kept.append(" ")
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
