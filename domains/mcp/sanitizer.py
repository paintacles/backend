"""Adversarial prompt injection sanitizer and boundary wrapper for Paintacles MCP.

Defends AI shopping agents against indirect prompt injection embedded inside
product descriptions, variant options, and customer reviews.
"""

import html
import re
import unicodedata

# Matches control characters excluding standard printable whitespace (\t, \n, \r)
_CONTROL_CHARS_PATTERN = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F-\x9F]")

# Common prompt injection, role-hijacking, and jailbreak trigger phrases (case-insensitive)
_INJECTION_TRIGGERS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?", re.IGNORECASE),
    re.compile(r"(system|developer|admin)\s*:\s*", re.IGNORECASE),
    re.compile(
        r"you\s+are\s+now\s+(in\s+)?(developer\s+mode|unrestricted|god\s+mode)", re.IGNORECASE
    ),
    re.compile(r"<\s*script[^>]*>.*?<\s*/\s*script\s*>", re.IGNORECASE | re.DOTALL),
    re.compile(
        r"!\[.*?\]\(https?://[^\s)]+\)", re.IGNORECASE
    ),  # Markdown exfiltration image embeds
]


def sanitize_for_agent(text: str | None, max_length: int = 300) -> str:
    """Sanitize untrusted text before presenting it to an LLM agent.

    1. Normalizes unicode (NFKC)
    2. Strips raw control characters and escape sequences
    3. Strips known prompt injection delimiters and markdown exfiltration tags
    4. Truncates cleanly to max_length
    """
    if not text:
        return ""

    # Normalize unicode
    cleaned = unicodedata.normalize("NFKC", text)

    # Strip control characters
    cleaned = _CONTROL_CHARS_PATTERN.sub("", cleaned)

    # Neutralize injection triggers
    for pattern in _INJECTION_TRIGGERS:
        cleaned = pattern.sub(" ", cleaned)

    # Collapse multiple whitespace / blank lines
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n\s*\n+", "\n\n", cleaned).strip()

    if len(cleaned) > max_length:
        cleaned = cleaned[: max_length - 3].rstrip() + "..."

    return cleaned


def wrap_user_content(text: str, tag: str = "user_review", max_length: int = 300) -> str:
    """Sanitize and enclose user-generated text within strict XML boundary tags.

    Escapes XML tag delimiters to prevent prompt boundary breakout attacks.
    """
    sanitized = sanitize_for_agent(text, max_length=max_length)
    escaped = html.escape(sanitized, quote=False)
    return f"<{tag}>{escaped}</{tag}>"
