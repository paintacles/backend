"""Write the API's OpenAPI document to openapi.json at the repo root.

    python scripts/export_openapi.py          # rewrite openapi.json
    python scripts/export_openapi.py --check  # exit 1 if openapi.json is out of date

The document comes from the app's own routes and Pydantic models, so it needs no database
or credentials. Re-run it after any route or schema change and commit the result; the test
suite fails when the committed file is stale. Per-domain behaviour lives in docs/api/.
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Importing the app runs the boot checks, which only warn outside production.
os.environ.setdefault("SECRET_KEY", "openapi-export-only-secret-padded-32b")

TARGET = ROOT / "openapi.json"


def render() -> str:
    from main import app

    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    fresh = render()
    if "--check" in sys.argv:
        if not TARGET.exists() or TARGET.read_text() != fresh:
            print("openapi.json is out of date: run python scripts/export_openapi.py")
            return 1
        return 0
    TARGET.write_text(fresh)
    print(f"wrote {TARGET.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
