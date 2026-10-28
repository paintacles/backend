import importlib
import sys

import pytest

from core import landing


async def test_the_root_address_serves_the_landing_page(client):
    r = await client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "Paintacles" in r.text and landing.TAGLINE in r.text
    assert 'href="/health"' in r.text
    assert 'rel="icon" href="/favicon.ico"' in r.text
    assert 'rel="icon" href="/favicon.svg"' in r.text


async def test_the_landing_and_static_assets_are_not_in_the_api_schema(client):
    r = await client.get("/openapi.json")
    paths = r.json()["paths"]
    assert "/" not in paths
    assert "/robots.txt" not in paths
    assert "/robot.txt" not in paths
    assert "/favicon.ico" not in paths
    assert "/favicon.svg" not in paths


async def test_robots_txt_and_robot_txt_disallow_all_indexing(client):
    for path in ("/robots.txt", "/robot.txt"):
        r = await client.get(path)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/plain")
        assert "User-agent: *" in r.text
        assert "Disallow: /" in r.text
        assert "public, max-age=" in r.headers.get("cache-control", "")


async def test_favicon_endpoints_serve_static_files(client):
    r_ico = await client.get("/favicon.ico")
    assert r_ico.status_code == 200
    assert "icon" in r_ico.headers["content-type"]
    assert len(r_ico.content) > 0

    r_svg = await client.get("/favicon.svg")
    assert r_svg.status_code == 200
    assert r_svg.headers["content-type"].startswith("image/svg+xml")
    assert len(r_svg.content) > 0

    r_static = await client.get("/static/favicon.ico")
    assert r_static.status_code == 200
    assert r_static.content == r_ico.content


def test_the_storefront_link_uses_the_configured_url_and_is_escaped(monkeypatch):
    monkeypatch.setenv("FRONTEND_BASE_URL", 'https://shop.example/"><script>')
    html = landing.landing_html()
    assert "<script>" not in html and "Visit the shop" in html


def test_no_storefront_link_when_the_url_is_unusable(monkeypatch):
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.delenv("FRONTEND_BASE_URL", raising=False)
    assert "Visit the shop" not in landing.landing_html()


@pytest.fixture
def import_main_as(monkeypatch):
    """Import main fresh with core.config.ENV patched, then put back the module other tests share."""
    original = sys.modules["main"]
    monkeypatch.setattr("core.boot.run_boot_checks", lambda *a, **k: [])

    def load(env: str):
        monkeypatch.setattr("core.config.ENV", env)
        sys.modules.pop("main")
        return importlib.import_module("main")

    yield load
    sys.modules["main"] = original


def test_docs_are_off_in_production_and_on_elsewhere(import_main_as):
    for env in ("local", "staging", "test"):
        app = import_main_as(env).app
        assert (app.docs_url, app.redoc_url, app.openapi_url) == (
            "/docs",
            "/redoc",
            "/openapi.json",
        )
    app = import_main_as("production").app
    assert (app.docs_url, app.redoc_url, app.openapi_url) == (None, None, None)


def test_the_copy_keeps_to_the_brand_rules():
    html = landing.landing_html().lower()
    for banned in ("print on demand", "print-on-demand", "printify", "printful"):
        assert banned not in html


def test_the_page_carries_the_brand_logo_inline_with_a_text_name():
    html = landing.landing_html()
    assert html.count("<svg") == 1
    assert 'role="img"' in html and 'aria-label="Paintacles"' in html
    assert html.count("<h1>") == 1


def test_the_inlined_logo_is_inert():
    import re

    svg = landing.LOGO_SVG
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    assert not re.search(
        r"<script|<foreignObject|<image|<use|<style|\bon\w+\s*=|javascript:|href\s*=",
        svg,
        re.IGNORECASE,
    )
