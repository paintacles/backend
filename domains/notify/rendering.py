"""Renders an email from its Jinja templates: `render(name, context) -> (subject, html, text)`.

Each email is two files in `templates/emails/`: `<name>.txt.j2` (plain text, and the home of the
subject and the inbox preview line) and `<name>.html.j2` (the branded message, built on the
layouts and macros beside it). HTML is autoescaped, so a value in the context can never inject
markup; text is not, so a subject never carries `&amp;`.

Strict: a key the template needs and the registry gives no default for raises, rather than
sending a blank where it belonged.
"""

import os
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from core.config import company_postal_address
from domains.notify.registry import MARKETING, TEMPLATE_META

TEMPLATE_DIR = Path(__file__).parent / "templates"

# The Paintacles colour system (brand colours come from the logo files; scale step 500 is the
# logo colour). Semantic tokens: light value, then the dark-mode value where it differs.
BRAND: dict[str, str] = {
    "navy": "#2e3a59",
    "navy_200": "#c6cad3",
    "amber": "#db7c0c",
    "ink": "#1e1d1c",
    "cream": "#f4f1ec",
    "white": "#ffffff",
    "muted": "#606981",  # muted-foreground on cream and on white (4.9 and 5.5)
    "border": "#d1d1d3",
    "hairline": "#e5e3e1",
    "ocean": "#055c9d",  # focus ring only
    "serif": "'Fraunces', Georgia, 'Times New Roman', serif",
    "sans": "'Hanken Grotesk', 'Segoe UI', Arial, Helvetica, sans-serif",
    "shadow": "0 1px 2px rgba(30,29,28,0.06), 0 12px 32px -12px rgba(46,58,89,0.28)",
}


def _safe_url(url: object) -> str:
    """The URL if it is http(s), else nothing: a link in an email never runs script."""
    text = str(url or "")
    return text if text.startswith(("https://", "http://")) else ""


_ENV = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=select_autoescape(enabled_extensions=("html.j2",), default=False),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
)
_ENV.filters["safe_url"] = _safe_url


def _logo() -> dict[str, str] | None:
    """The logo images, when both are configured (light and dark need separate files). Without
    them the message carries the name as a text wordmark, so there is never a broken image."""
    light = os.getenv("EMAIL_LOGO_URL", "").strip()
    dark = os.getenv("EMAIL_LOGO_DARK_URL", "").strip()
    if light.startswith("https://") and dark.startswith("https://"):
        return {"light": light, "dark": dark}
    return None


def render(template: str, context: dict[str, Any]) -> tuple[str, str, str]:
    """Returns (subject, html, text). Unknown template raises ValueError."""
    meta = TEMPLATE_META.get(template)
    if meta is None:
        raise ValueError(f"unknown template: {template}")
    # A blank or null value for a key that has a default means "not given" (a customer with no
    # first name is "there", not "Hi ,").
    given = {k: v for k, v in context.items() if not (k in meta.defaults and v in (None, ""))}
    values = {
        **meta.defaults,
        **given,
        "brand": BRAND,
        "logo": _logo(),
        # Promotional mail carries the sender's postal address and why the reader gets it.
        "marketing": meta.category == MARKETING,
        "postal_address": company_postal_address(),
    }
    text_module = _ENV.get_template(f"emails/{template}.txt.j2").make_module(values)
    subject = " ".join(str(text_module.subject).split())  # one line, whatever the template did
    preheader = " ".join(str(text_module.preheader).split())
    html = _ENV.get_template(f"emails/{template}.html.j2").render(
        {**values, "subject": subject, "preheader": preheader}
    )
    return subject, html, str(text_module).lstrip("\n")
