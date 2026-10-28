"""The page at the API's root address: a short hello for anyone who opens it in a browser.

Static and self-contained (no scripts, no external fonts or images), so it can be served
from any deploy and never depends on the database. The copy is the constants below.
"""

from html import escape
from pathlib import Path

from core.config import ConfigError, frontend_base_url

# The brand logo, inlined so the page needs no other file. Read once at import. The lettering that
# is navy in the light version is switched to cream in dark mode by the page's own CSS.
LOGO_SVG = (Path(__file__).with_name("landing_logo.svg")).read_text(encoding="utf-8").strip()

TAGLINE = "Own the moment."
INTRO = (
    (
        "Paintacles is a seasonal design storefront. We sell finished products carrying designs "
        "made for the people and moments you love, so the times you share become something you "
        "can keep."
    ),
    (
        "Browse the collection, pick what fits the moment, and it arrives ready to give or "
        "enjoy. There is nothing to upload and nothing to customise: the designs are already made."
    ),
)
ABOUT_API = (
    "You have reached the API behind the shop. It runs the catalog, checkout, accounts and "
    "order tracking for the storefront, so there is nothing to click here."
)

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Paintacles</title>
<meta name="description" content="{tagline}">
<meta name="robots" content="noindex">
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<style>
  :root {{ --bg:#f4f1ec; --fg:#1e1d1c; --muted:#606981; --navy:#2e3a59; --amber:#db7c0c; --line:#e5e3e1; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --bg:#1e1d1c; --fg:#f4f1ec; --muted:#a9afbf; --navy:#c6cad3; --line:#343331; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; min-height:100vh; display:grid; place-items:center; padding:24px 16px;
    background:var(--bg); color:var(--fg);
    font:16px/1.6 'Hanken Grotesk','Segoe UI',Arial,Helvetica,sans-serif; }}
  main {{ max-width:34rem; }}
  h1 {{ margin:0 0 1rem; line-height:0; }}
  .logo {{ display:block; width:100%; max-width:26rem; height:auto; }}
  @media (prefers-color-scheme: dark) {{ .logo g[fill="#2e3a59"] {{ fill:#f4f1ec; }} }}
  .tag {{ margin:0 0 1.5rem; font:italic 1.25rem/1.4 'Fraunces',Georgia,serif; color:var(--amber); }}
  p {{ margin:0 0 1rem; }}
  .api {{ color:var(--muted); }}
  .cta {{ display:inline-block; margin:.5rem 0 2rem; padding:.7rem 1.25rem; border-radius:6px;
    background:var(--navy); color:var(--bg); text-decoration:none; font-weight:600; }}
  .cta:focus-visible {{ outline:3px solid #055c9d; outline-offset:2px; }}
  footer {{ padding-top:1rem; border-top:1px solid var(--line); font-size:.875rem; color:var(--muted); }}
  footer a {{ color:inherit; }}
</style>
</head>
<body>
<main>
  <h1>{logo}</h1>
  <p class="tag">{tagline}</p>
{intro}  <p class="api">{about_api}</p>
{cta}  <footer>API status: <a href="/health">operational</a></footer>
</main>
</body>
</html>
"""


def landing_html() -> str:
    """The page, with a link to the storefront when FRONTEND_BASE_URL is usable.

    :return: Formatted HTML document string.
    """
    try:
        shop = frontend_base_url()
    except ConfigError:
        shop = ""
    cta = f'  <a class="cta" href="{escape(shop, quote=True)}">Visit the shop</a>\n' if shop else ""
    intro = "".join(f"  <p>{escape(paragraph)}</p>\n" for paragraph in INTRO)
    return _PAGE.format(
        logo=LOGO_SVG, tagline=escape(TAGLINE), intro=intro, about_api=escape(ABOUT_API), cta=cta
    )
