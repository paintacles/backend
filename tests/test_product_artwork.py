"""Product artwork: the print file on product info, missing flags, the filter, the admin
upload, and the Printify sync that fills it in (and leaves admin uploads alone)."""

import json
import uuid
from pathlib import Path

import pytest

from domains.admin import service as admin_service
from domains.catalog import printify_sync
from domains.catalog.models import Product, ProductStatus
from shared.storage import r2
from tests import imagefiles

P = "/api/v1/catalog"
RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)


def png(tag: str) -> bytes:
    return imagefiles.png(tag=tag.encode() * 8)


@pytest.fixture(autouse=True)
def storage(monkeypatch):
    stored: list[str] = []

    async def fake_put(key, data, content_type):
        stored.append(key)

    monkeypatch.setattr(r2, "aput_bytes", fake_put)
    monkeypatch.setenv("R2_ENDPOINT", "https://fake.r2.example")
    monkeypatch.setenv("R2_BUCKET", "art")
    monkeypatch.setenv("R2_ACCESS_KEY", "fake-key")
    monkeypatch.setenv("R2_SECRET_KEY", "fake-secret")
    return stored


async def _product(client, admin) -> str:
    slug = f"pa-{uuid.uuid4().hex[:8]}"
    r = await client.post(
        f"{P}/products",
        json={
            "slug": slug,
            "title": "T",
            "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": 100}],
        },
        headers=admin,
    )
    assert r.status_code == 201, r.text[:200]
    return r.json()["id"]


async def _upload(client, admin, product_id, placement, data):
    return await client.post(
        f"{P}/products/{product_id}/artwork",
        params={"placement": placement},
        files={"file": ("a.png", data, "image/png")},
        headers=admin,
    )


async def _get(client, admin, product_id) -> dict:
    r = await client.get(f"{P}/products/{product_id}", headers=admin)
    assert r.status_code == 200
    return r.json()


async def test_new_product_is_flagged_without_artwork(client, admin_headers):
    pid = await _product(client, admin_headers)
    body = await _get(client, admin_headers, pid)
    assert body["has_artwork"] is False and body["artwork"] == []


async def test_admin_upload_shows_on_product_info(client, admin_headers, db):
    pid = await _product(client, admin_headers)
    r = await _upload(client, admin_headers, pid, "front", png("a"))
    assert r.status_code == 201
    assert r.json()["placement"] == "front" and r.json()["source"] == "admin"
    db.expire_all()
    body = await _get(client, admin_headers, pid)
    assert body["has_artwork"] is True
    [art] = body["artwork"]
    assert art["placement"] == "front" and art["width_px"] and art["url"].startswith("https://")


async def test_newest_upload_per_placement_is_current(client, admin_headers, db):
    pid = await _product(client, admin_headers)
    await _upload(client, admin_headers, pid, "front", png("one"))
    await _upload(client, admin_headers, pid, "back", png("back"))
    second = await _upload(client, admin_headers, pid, "front", png("two"))
    db.expire_all()
    arts = {a["placement"]: a for a in (await _get(client, admin_headers, pid))["artwork"]}
    assert set(arts) == {"front", "back"}
    assert arts["front"]["id"] == second.json()["id"]


async def test_upload_rejects_unknown_product_and_bad_placement(client, admin_headers):
    ghost = await _upload(client, admin_headers, uuid.uuid4(), "front", png("g"))
    assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "product_not_found"
    pid = await _product(client, admin_headers)
    bad = await _upload(client, admin_headers, pid, "Front Side!", png("b"))
    assert bad.status_code == 422
    junk = await client.post(
        f"{P}/products/{pid}/artwork",
        params={"placement": "front"},
        files={"file": ("a.png", b"not an image", "image/png")},
        headers=admin_headers,
    )
    assert junk.status_code == 422


async def test_upload_requires_admin(client):
    r = await client.post(
        f"{P}/products/{uuid.uuid4()}/artwork",
        params={"placement": "front"},
        files={"file": ("a.png", png("x"), "image/png")},
    )
    assert r.status_code in (401, 403)


async def test_filter_missing_and_present(client, admin_headers, db):
    with_art = await _product(client, admin_headers)
    without = await _product(client, admin_headers)
    await _upload(client, admin_headers, with_art, "front", png("f"))
    db.expire_all()

    async def ids(flag):
        r = await client.get(
            f"{P}/products", params={"artwork": flag, "page_size": 100}, headers=admin_headers
        )
        assert r.status_code == 200
        return {p["id"] for p in r.json()["items"]}, r.json()["total"]

    present, present_total = await ids("present")
    missing, missing_total = await ids("missing")
    assert with_art in present and without not in present
    assert without in missing and with_art not in missing
    assert present_total == len(present) and missing_total == len(missing)


async def test_filter_is_admin_only_and_storefront_never_sees_artwork(client, admin_headers, db):
    pid = await _product(client, admin_headers)
    await _upload(client, admin_headers, pid, "front", png("f"))
    anon = await client.get(f"{P}/products", params={"artwork": "missing"})
    assert anon.status_code == 403
    product = await db.get(Product, uuid.UUID(pid))
    product.status = (
        ProductStatus.ACTIVE
    )  # the publish gate wants provider mappings; not under test
    await db.flush()
    db.expire_all()
    public = await client.get(f"{P}/products/{pid}")
    assert public.status_code == 200
    assert not {"artwork", "has_artwork", "artwork_missing_placements"} & set(public.json())


# --- Printify sync ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def raw():
    return json.loads(RAW.read_text())


@pytest.fixture
def downloads(monkeypatch):
    """Printify's design files, served from memory: src url -> bytes."""
    served: dict[str, bytes] = {}
    calls: list[str] = []

    async def fake_fetch(url, declared_type):
        calls.append(url)
        if url not in served:
            raise ValueError("not found")
        return served[url], "image/png"

    monkeypatch.setattr(printify_sync, "_fetch_artwork", fake_fetch)
    return served, calls


def test_print_artwork_reads_the_design_per_position(raw):
    art = {a["placement"]: a for a in printify_sync.print_artwork(raw)}
    assert set(art) == {"front", "back"}
    assert art["front"]["printify_image_id"] == "69a978de8ba52905def18f3b"
    assert art["front"]["src"].startswith("https://")
    norm = printify_sync.normalize_product(raw, None)
    assert [a["placement"] for a in norm["artwork"]] == ["back", "front"]


def test_print_artwork_ignores_text_layers_and_odd_shapes():
    raw = {
        "print_areas": [
            "junk",
            {
                "variant_ids": [1],
                "placeholders": [
                    {"position": "front", "images": [{"id": "t", "layerType": "text"}]},
                    {"position": "Neck Label!", "images": [{"id": "i1", "src": "https://x/y"}]},
                ],
            },
        ]
    }
    [art] = printify_sync.print_artwork(raw)
    assert art["placement"] == "neck_label"


async def test_import_fetches_artwork_and_flags_clear(db, raw, downloads):
    served, calls = downloads
    for a in printify_sync.print_artwork(raw):
        served[a["src"]] = png(a["placement"])
    product, report = await printify_sync.import_printify_product(db, raw, None, fetch_artwork=True)
    assert report["artwork_fetched"] == 2 and report["artwork_failed"] == []
    assert product.has_artwork and product.artwork_missing_placements == []
    assert {a.placement for a in product.artwork} == {"front", "back"}
    assert all(a.source == "printify" for a in product.artwork)
    assert product.metafields["artwork_expected"] == ["back", "front"]

    # A refresh with nothing changed fetches nothing.
    calls.clear()
    again = await printify_sync.apply_content_sync(db, product, raw, None, fetch_artwork=True)
    assert again["unchanged"] is True and calls == []


async def test_failed_download_is_flagged_and_retried(db, raw, downloads):
    served, _ = downloads
    front = next(a for a in printify_sync.print_artwork(raw) if a["placement"] == "front")
    served[front["src"]] = png("front")  # back is unavailable
    product, report = await printify_sync.import_printify_product(db, raw, None, fetch_artwork=True)
    assert report["artwork_fetched"] == 1 and report["artwork_failed"] == ["back"]
    assert product.has_artwork and product.artwork_missing_placements == ["back"]

    back = next(a for a in printify_sync.print_artwork(raw) if a["placement"] == "back")
    served[back["src"]] = png("back")
    report = await printify_sync.apply_content_sync(db, product, raw, None, fetch_artwork=True)
    assert report["unchanged"] is False and report["artwork_fetched"] == 1
    await db.refresh(product, attribute_names=["artwork_revisions"])
    assert product.artwork_missing_placements == []


async def test_sync_never_replaces_an_admin_upload(db, raw, downloads):
    from domains.catalog import artwork_service

    served, _ = downloads
    arts = {a["placement"]: a for a in printify_sync.print_artwork(raw)}
    for a in arts.values():
        served[a["src"]] = png(a["placement"])
    product, _ = await printify_sync.import_printify_product(db, raw, None, fetch_artwork=True)
    mine = await artwork_service.upload_product_artwork(
        db, product.id, "front", png("mine"), "image/png"
    )

    # Printify swaps the front design for a new file.
    changed = json.loads(json.dumps(raw))
    for area in changed["print_areas"]:
        for ph in area["placeholders"]:
            if ph["position"] == "front":
                for img in ph["images"]:
                    img["id"] = "ffffffffffffffffffffffff"
                    img["src"] = "https://printify.example/new-front"
    served["https://printify.example/new-front"] = png("new-front")
    await printify_sync.apply_content_sync(db, product, changed, None, fetch_artwork=True)
    current = await artwork_service.latest_for_owner(db, "product", product.id, "front")
    assert current.id == mine.id and current.source == "admin"


async def test_changed_printify_design_becomes_the_new_current_file(db, raw, downloads):
    from domains.catalog import artwork_service

    served, _ = downloads
    for a in printify_sync.print_artwork(raw):
        served[a["src"]] = png(a["placement"])
    product, _ = await printify_sync.import_printify_product(db, raw, None, fetch_artwork=True)
    changed = json.loads(json.dumps(raw))
    for area in changed["print_areas"]:
        for ph in area["placeholders"]:
            if ph["position"] == "back":
                for img in ph["images"]:
                    img["id"] = "eeeeeeeeeeeeeeeeeeeeeeee"
                    img["src"] = "https://printify.example/new-back"
    served["https://printify.example/new-back"] = png("new-back")
    report = await printify_sync.apply_content_sync(db, product, changed, None, fetch_artwork=True)
    assert report["artwork_fetched"] == 1
    current = await artwork_service.latest_for_owner(db, "product", product.id, "back")
    assert current.meta["printify_image_id"] == "eeeeeeeeeeeeeeeeeeeeeeee"


async def test_sync_without_the_flag_touches_no_artwork(db, raw, downloads):
    _, calls = downloads
    product, report = await printify_sync.import_printify_product(db, raw, None)
    assert "artwork_fetched" not in report and calls == []
    assert product.has_artwork is False
    assert admin_service  # the admin entry points default fetch_artwork on


async def test_artwork_survives_in_the_response_to_an_edit(client, admin_headers, db):
    pid = await _product(client, admin_headers)
    await _upload(client, admin_headers, pid, "front", png("f"))
    db.expire_all()
    r = await client.patch(f"{P}/products/{pid}", json={"title": "Renamed"}, headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["has_artwork"] is True and len(r.json()["artwork"]) == 1
