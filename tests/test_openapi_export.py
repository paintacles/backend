"""openapi.json is generated from the routes; a route or schema change must refresh it."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_committed_openapi_matches_the_app():
    from scripts.export_openapi import render

    committed = (ROOT / "openapi.json").read_text()
    assert committed == render(), "openapi.json is stale: run python scripts/export_openapi.py"


def test_openapi_covers_the_versioned_api():
    spec = json.loads((ROOT / "openapi.json").read_text())
    assert spec["openapi"].startswith("3.")
    assert any(p.startswith("/api/v1/") for p in spec["paths"])
