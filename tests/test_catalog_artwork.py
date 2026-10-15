"""Artwork: per-owner revisions, upload validation, storage-outage responses.

Pins the artwork audit findings: identical bytes uploaded for a second variant
were attached to the first one, reverting to an older file never became
"latest", nonexistent variants accepted uploads, any bytes passed as an image,
and storage faults leaked configuration as a 422.
"""

import uuid

import pytest
from botocore.exceptions import ClientError
from sqlalchemy import func, select

from domains.catalog import artwork_service
from domains.catalog.artwork_models import ArtworkAsset
from shared.storage import r2

P = "/api/v1/catalog"
PNG = b"\x89PNG\r\n\x1a\n"


def png(tag: str) -> bytes:
    return PNG + tag.encode() * 8


@pytest.fixture
def puts(monkeypatch):
    """Replace the network write; record every object stored."""
    stored: list[str] = []

    async def fake_put(key, data, content_type):
        stored.append(key)

    monkeypatch.setattr(r2, "aput_bytes", fake_put)
    return stored


async def _variant(client, admin) -> str:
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
    return r.json()["variants"][0]["id"]


async def _upload(client, admin, variant_id, data, content_type="image/png"):
    return await client.post(
        f"{P}/variants/{variant_id}/artwork",
        files={"file": ("a", data, content_type)},
        headers=admin,
    )


async def test_same_bytes_for_two_variants_give_each_its_own_asset(client, admin_headers, db, puts):
    a, b = await _variant(client, admin_headers), await _variant(client, admin_headers)
    ra = await _upload(client, admin_headers, a, png("same"))
    rb = await _upload(client, admin_headers, b, png("same"))
    assert ra.status_code == rb.status_code == 201
    assert ra.json()["owner_id"] == a and rb.json()["owner_id"] == b
    assert ra.json()["id"] != rb.json()["id"]
    # One stored object, two owners: dedupe happens in the object store.
    assert ra.json()["storage_key"] == rb.json()["storage_key"]
    for variant_id, asset_id in ((a, ra.json()["id"]), (b, rb.json()["id"])):
        latest = await artwork_service.latest_for_variant(db, uuid.UUID(variant_id))
        assert latest is not None and str(latest.id) == asset_id


async def test_repeating_the_current_artwork_is_idempotent(client, admin_headers, db, puts):
    v = await _variant(client, admin_headers)
    first = await _upload(client, admin_headers, v, png("one"))
    again = await _upload(client, admin_headers, v, png("one"))
    assert first.json()["id"] == again.json()["id"]
    count = await db.scalar(select(func.count()).select_from(ArtworkAsset))
    assert count == 1
    assert len(puts) == 1  # no second write for the same current bytes


async def test_reverting_to_older_artwork_becomes_the_latest(client, admin_headers, db, puts):
    v = await _variant(client, admin_headers)
    x1 = await _upload(client, admin_headers, v, png("X"))
    y = await _upload(client, admin_headers, v, png("Y"))
    x2 = await _upload(client, admin_headers, v, png("X"))
    ids = {x1.json()["id"], y.json()["id"], x2.json()["id"]}
    assert len(ids) == 3  # the revert is a new revision, history is kept
    latest = await artwork_service.latest_for_variant(db, uuid.UUID(v))
    assert str(latest.id) == x2.json()["id"]
    assert latest.storage_key == x1.json()["storage_key"]


async def test_nonexistent_variant_is_404_and_nothing_is_stored(client, admin_headers, db, puts):
    r = await _upload(client, admin_headers, str(uuid.uuid4()), png("ghost"))
    assert r.status_code == 404 and r.json()["error"]["code"] == "variant_not_found"
    assert puts == []
    assert await db.scalar(select(func.count()).select_from(ArtworkAsset)) == 0


GOOD = {
    "image/png": PNG + b"x" * 8,
    "image/jpeg": b"\xff\xd8\xff\xe0" + b"x" * 8,
    "image/webp": b"RIFF\x00\x00\x00\x00WEBPVP8 ",
    "image/tiff": b"II*\x00" + b"x" * 8,
    "application/pdf": b"%PDF-1.7\n" + b"x" * 8,
}


@pytest.mark.parametrize("content_type", sorted(GOOD))
async def test_real_file_signatures_are_accepted(client, admin_headers, puts, content_type):
    v = await _variant(client, admin_headers)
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
        (b"\x89PNG\r\n\x1a\n", "text/html"),
    ],
)
async def test_bytes_that_do_not_match_the_declared_type_are_rejected(
    client, admin_headers, puts, data, content_type
):
    v = await _variant(client, admin_headers)
    r = await _upload(client, admin_headers, v, data, content_type)
    assert r.status_code == 422 and r.json()["error"]["code"] == "artwork_rejected"
    assert puts == []


async def test_oversize_upload_is_rejected_without_a_write(
    client, admin_headers, puts, monkeypatch
):
    monkeypatch.setattr(r2, "MAX_BYTES", 1024)
    v = await _variant(client, admin_headers)
    r = await _upload(client, admin_headers, v, PNG + b"x" * 2048)
    assert r.status_code == 422 and r.json()["error"]["code"] == "artwork_rejected"
    assert puts == []


async def test_unconfigured_storage_is_a_503_that_names_nothing(client, admin_headers, monkeypatch):
    for name in ("R2_ENDPOINT", "R2_BUCKET", "R2_ACCESS_KEY", "R2_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    v = await _variant(client, admin_headers)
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
    v = await _variant(client, admin_headers)
    r = await _upload(client, admin_headers, v, png("boom"))
    assert r.status_code == 503 and r.json()["error"]["code"] == "storage_unavailable"
    assert "secret-bucket-xyz" not in r.text and "AccessDenied" not in r.text


async def test_upload_grant_is_503_when_unconfigured_and_422_for_bad_types(
    client, admin_headers, monkeypatch
):
    for name in ("R2_ENDPOINT", "R2_BUCKET", "R2_ACCESS_KEY", "R2_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    ok = await client.post(
        f"{P}/media/upload-grant",
        json={"filename": "a.png", "content_type": "image/png"},
        headers=admin_headers,
    )
    assert ok.status_code == 503 and "R2_" not in ok.text
    bad = await client.post(
        f"{P}/media/upload-grant",
        json={"filename": "a.exe", "content_type": "application/x-msdownload"},
        headers=admin_headers,
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "artwork_rejected"
    anon = await client.post(
        f"{P}/media/upload-grant", json={"filename": "a.png", "content_type": "image/png"}
    )
    assert anon.status_code == 401
