"""Artwork: per-position revisions, upload validation, storage-outage responses.

Artwork is a product's print files, one current file per print position. Pins the artwork
audit findings: identical bytes uploaded for a second owner were attached to the first one,
reverting to an older file never became "latest", nonexistent owners accepted uploads, any
bytes passed as an image, and storage faults leaked configuration as a 422.
"""

import uuid

import pytest
from botocore.exceptions import ClientError
from sqlalchemy import func, select

from domains.catalog import artwork_service
from domains.catalog.artwork_models import ArtworkAsset
from shared.storage import r2
from tests import imagefiles

P = "/api/v1/catalog"


def png(tag: str) -> bytes:
    """A printable-size PNG whose bytes differ per tag (so revisions are distinguishable)."""
    return imagefiles.png(tag=tag.encode() * 8)


@pytest.fixture
def puts(monkeypatch):
    """Replace the network write; record every object stored."""
    stored: list[str] = []

    async def fake_put(key, data, content_type):
        stored.append(key)

    monkeypatch.setattr(r2, "aput_bytes", fake_put)
    return stored


async def _product(client, admin) -> str:
    slug = f"art-{uuid.uuid4().hex[:8]}"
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


async def _upload(client, admin, product_id, data, content_type="image/png", placement="front"):
    return await client.post(
        f"{P}/products/{product_id}/artwork?placement={placement}",
        files={"file": ("a", data, content_type)},
        headers=admin,
    )


async def test_same_bytes_for_two_products_give_each_its_own_asset(client, admin_headers, db, puts):
    a, b = await _product(client, admin_headers), await _product(client, admin_headers)
    ra = await _upload(client, admin_headers, a, png("same"))
    rb = await _upload(client, admin_headers, b, png("same"))
    assert ra.status_code == rb.status_code == 201
    assert ra.json()["id"] != rb.json()["id"]
    # One stored object, two owners: dedupe happens in the object store.
    assert ra.json()["storage_key"] == rb.json()["storage_key"]
    for product_id, asset_id in ((a, ra.json()["id"]), (b, rb.json()["id"])):
        latest = await artwork_service.latest_for_placement(db, uuid.UUID(product_id), "front")
        assert latest is not None and str(latest.id) == asset_id
        assert str(latest.owner_id) == product_id


async def test_the_same_bytes_at_two_positions_are_two_revisions(client, admin_headers, db, puts):
    p_ = await _product(client, admin_headers)
    front = await _upload(client, admin_headers, p_, png("same"), placement="front")
    back = await _upload(client, admin_headers, p_, png("same"), placement="back")
    assert front.status_code == back.status_code == 201
    assert front.json()["id"] != back.json()["id"]
    assert front.json()["placement"] == "front" and back.json()["placement"] == "back"
    assert front.json()["storage_key"] == back.json()["storage_key"]


async def test_repeating_the_current_artwork_is_idempotent(client, admin_headers, db, puts):
    v = await _product(client, admin_headers)
    first = await _upload(client, admin_headers, v, png("one"))
    again = await _upload(client, admin_headers, v, png("one"))
    assert first.json()["id"] == again.json()["id"]
    count = await db.scalar(select(func.count()).select_from(ArtworkAsset))
    assert count == 1
    assert len(puts) == 1  # no second write for the same current bytes


async def test_reverting_to_older_artwork_becomes_the_latest(client, admin_headers, db, puts):
    v = await _product(client, admin_headers)
    x1 = await _upload(client, admin_headers, v, png("X"))
    y = await _upload(client, admin_headers, v, png("Y"))
    x2 = await _upload(client, admin_headers, v, png("X"))
    ids = {x1.json()["id"], y.json()["id"], x2.json()["id"]}
    assert len(ids) == 3  # the revert is a new revision, history is kept
    latest = await artwork_service.latest_for_placement(db, uuid.UUID(v), "front")
    assert str(latest.id) == x2.json()["id"]
    assert latest.storage_key == x1.json()["storage_key"]


async def test_nonexistent_product_is_404_and_nothing_is_stored(client, admin_headers, db, puts):
    r = await _upload(client, admin_headers, str(uuid.uuid4()), png("ghost"))
    assert r.status_code == 404 and r.json()["error"]["code"] == "product_not_found"
    assert puts == []
    assert await db.scalar(select(func.count()).select_from(ArtworkAsset)) == 0


@pytest.mark.parametrize("placement", ["Front", "front side", "x" * 33, "../x", "é"])
async def test_a_malformed_position_is_a_422_and_nothing_is_stored(
    client, admin_headers, db, puts, placement
):
    v = await _product(client, admin_headers)
    r = await client.post(
        f"{P}/products/{v}/artwork",
        params={"placement": placement},
        files={"file": ("a", png("pos"), "image/png")},
        headers=admin_headers,
    )
    assert r.status_code == 422 and puts == []


async def test_a_position_is_required(client, admin_headers, puts):
    v = await _product(client, admin_headers)
    r = await client.post(
        f"{P}/products/{v}/artwork",
        files={"file": ("a", png("pos"), "image/png")},
        headers=admin_headers,
    )
    assert r.status_code == 422 and puts == []


GOOD = imagefiles.GOOD


@pytest.mark.parametrize("content_type", sorted(GOOD))
async def test_real_file_signatures_are_accepted(client, admin_headers, puts, content_type):
    v = await _product(client, admin_headers)
    r = await _upload(client, admin_headers, v, GOOD[content_type], content_type)
    assert r.status_code == 201, r.text[:200]


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (b"MZ\x90\x00 not an image at all", "image/png"),
        (GOOD["image/png"], "image/jpeg"),  # wrong type for the bytes
        (GOOD["application/pdf"], "image/png"),
        (b"plain text", "application/pdf"),
        (b"", "image/png"),
        (GOOD["image/png"], "text/html"),
    ],
)
async def test_bytes_that_do_not_match_the_declared_type_are_rejected(
    client, admin_headers, puts, data, content_type
):
    v = await _product(client, admin_headers)
    r = await _upload(client, admin_headers, v, data, content_type)
    assert r.status_code == 422 and r.json()["error"]["code"] == "artwork_rejected"
    assert puts == []


async def test_oversize_upload_is_rejected_without_a_write(
    client, admin_headers, puts, monkeypatch
):
    monkeypatch.setattr(r2, "MAX_BYTES", 1024)
    v = await _product(client, admin_headers)
    r = await _upload(client, admin_headers, v, imagefiles.png(tag=b"x" * 2048))
    assert r.status_code == 422 and r.json()["error"]["code"] == "artwork_rejected"
    assert puts == []


async def test_unconfigured_storage_is_a_503_that_names_nothing(client, admin_headers, monkeypatch):
    for name in ("R2_ENDPOINT", "R2_BUCKET", "R2_ACCESS_KEY", "R2_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    v = await _product(client, admin_headers)
    r = await _upload(client, admin_headers, v, png("cfg"))
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "storage_unavailable"
    assert "R2_" not in r.text


async def test_backend_failure_is_a_503_that_leaks_no_backend_text(
    client, admin_headers, monkeypatch
):
    for name in ("R2_ENDPOINT", "R2_BUCKET", "R2_ACCESS_KEY", "R2_SECRET_KEY"):
        monkeypatch.setenv(name, "x")

    class Boom:
        def put_object(self, **kwargs):
            raise ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "bucket secret-bucket-xyz denied"}},
                "PutObject",
            )

    monkeypatch.setattr(r2, "_client", lambda: Boom())
    v = await _product(client, admin_headers)
    r = await _upload(client, admin_headers, v, png("boom"))
    assert r.status_code == 503 and r.json()["error"]["code"] == "storage_unavailable"
    assert "secret-bucket-xyz" not in r.text and "AccessDenied" not in r.text


async def test_stored_asset_reports_its_pixel_size(client, admin_headers, puts):
    v = await _product(client, admin_headers)
    r = await _upload(client, admin_headers, v, imagefiles.png(2400, 3600))
    assert r.status_code == 201
    assert (r.json()["width_px"], r.json()["height_px"]) == (2400, 3600)


async def test_pdf_has_no_pixel_size_and_is_not_policed(client, admin_headers, puts):
    v = await _product(client, admin_headers)
    r = await _upload(client, admin_headers, v, imagefiles.pdf(), "application/pdf")
    assert r.status_code == 201
    assert r.json()["width_px"] is None and r.json()["height_px"] is None


async def test_thumbnail_is_refused_before_anything_is_stored(client, admin_headers, db, puts):
    v = await _product(client, admin_headers)
    r = await _upload(client, admin_headers, v, imagefiles.png(640, 480))
    assert r.status_code == 422 and r.json()["error"]["code"] == "artwork_rejected"
    assert "too small to print" in r.json()["error"]["message"]
    assert puts == []
    assert await db.scalar(select(func.count()).select_from(ArtworkAsset)) == 0


async def test_unreadable_header_is_refused(client, admin_headers, puts):
    v = await _product(client, admin_headers)
    truncated = b"\x89PNG\r\n\x1a\n" + b"not an IHDR chunk"
    r = await _upload(client, admin_headers, v, truncated)
    assert r.status_code == 422 and "dimensions" in r.json()["error"]["message"]


async def test_minimum_is_configurable(client, admin_headers, puts, monkeypatch):
    monkeypatch.setenv("ARTWORK_MIN_PIXELS", "300")
    v = await _product(client, admin_headers)
    assert (await _upload(client, admin_headers, v, imagefiles.png(640, 480))).status_code == 201
