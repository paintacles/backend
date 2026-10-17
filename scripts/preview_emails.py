"""Render every email to a folder so a design change can be looked at in a browser.

    python scripts/preview_emails.py [out_dir]        (default: ./email-previews)

Writes <name>.html and <name>.txt for each of the 24 emails, using the sample contexts in
domains/notify/samples.py, plus an index.html that links them. Set EMAIL_LOGO_URL and
EMAIL_LOGO_DARK_URL first to preview with the logo images instead of the text wordmark.
Open the files in a browser, and switch your system to dark mode to see the dark layout.
"""

import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from domains.notify.registry import TEMPLATE_META, TEMPLATES
from domains.notify.rendering import render
from domains.notify.samples import SAMPLE_CONTEXTS


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in TEMPLATES:
        subject, body, text = render(name, SAMPLE_CONTEXTS[name])
        (out / f"{name}.html").write_text(body)
        (out / f"{name}.txt").write_text(text)
        meta = TEMPLATE_META[name]
        kind = "mandatory" if meta.mandatory else "optional"
        rows.append(
            f'<tr><td><a href="{name}.html">{html.escape(name)}</a></td>'
            f"<td>{html.escape(subject)}</td><td>{meta.category} ({kind})</td>"
            f'<td><a href="{name}.txt">text</a></td></tr>'
        )
    (out / "index.html").write_text(
        "<!DOCTYPE html><meta charset=utf-8><title>Email previews</title>"
        "<style>body{font:15px/1.5 system-ui;margin:32px}td{padding:4px 16px 4px 0}</style>"
        f"<h1>Paintacles emails</h1><table>{''.join(rows)}</table>"
    )
    print(f"wrote {len(TEMPLATES)} emails to {out}/index.html")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "email-previews"))
