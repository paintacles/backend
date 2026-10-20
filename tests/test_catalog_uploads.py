"""Direct uploads of a product's print file: grant, then finalize.

A signed upload sends bytes straight to storage, so nothing about them can be
trusted until finalize reads them back. These tests run the real orchestration
against an in-memory bucket with S3 ETag semantics (tests/fake_r2.py).
"""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from domains.catalog import artwork_service
from domains.catalog.artwork_models import ArtworkAsset, GrantStatus, UploadGrant
from domains.catalog.errors import GrantNotFoundError
from shared.storage import r2
from shared.storage.errors import StorageUnavailableError
from tests import imagefiles
from tests.fake_r2 import FakeBucket

P = "/api/v1/catalog"


@pytest.fixture
def bucket(monkeypatch):
    return FakeBucket().install(monkeypatch)


async def _product(client, admin) -> str:
    slug = f"up-{uuid.uuid4().hex[:8]}"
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


async def _grant(client, admin, product_id, content_type="image/png", placement="front"):
    return await client.post(
        f"{P}/media/upload-grant",
        json={
            "product_id": product_id,
            "placement": placement,
            "content_type": content_type,
            "filename": "a.png",
        },
        headers=admin,
    )


async def _finalize(client, admin, grant_id):
    return await client.post(f"{P}/media/upload-grant/{grant_id}/finalize", headers=admin)


async def _status(db, grant_id) -> GrantStatus:
    row = (
        await db.execute(select(UploadGrant).where(UploadGrant.id == uuid.UUID(grant_id)))
    ).scalar_one()
    await db.refresh(row)
    return row.status


async def _uploaded(client, admin, bucket, product_id, data, content_type="image/png"):
    """Grant, 'upload from the browser', and return (grant response json, bytes)."""
    g = await _grant(client, admin, product_id, content_type)
    assert g.status_code == 200, g.text[:300]
    bucket.put(g.json()["storage_key"], data, content_type)
    return g.json()


# --- happy path ---------------------------------------------------------------------------


async def test_grant_describes_a_pending_upload(client, admin_headers, db, bucket):
    v = await _product(client, admin_headers)
    r = await _grant(client, admin_headers, v)
    body = r.json()
    assert r.status_code == 200
    assert body["storage_key"].startswith("uploads/") and body["max_bytes"] == r2.MAX_BYTES
    assert f"ttl={artwork_service.GRANT_UPLOAD_TTL_SECONDS}" in body["upload_url"]
    assert await _status(db, body["grant_id"]) == GrantStatus.PENDING
    expires = datetime.fromisoformat(body["expires_at"])
    expires = expires if expires.tzinfo else expires.replace(tzinfo=UTC)  # SQLite drops the zone
    assert timedelta(minutes=50) < expires - datetime.now(UTC) <= timedelta(hours=1)


async def test_finalize_registers_the_artwork_and_moves_it_to_its_immutable_key(
    client, admin_headers, db, bucket
):
    v = await _product(client, admin_headers)
    data = imagefiles.png(2400, 3600)
    grant = await _uploaded(client, admin_headers, bucket, v, data)

    r = await _finalize(client, admin_headers, grant["grant_id"])
    assert r.status_code == 201, r.text[:300]
    asset = r.json()
    digest = hashlib.sha256(data).hexdigest()
    assert asset["storage_key"] == f"artworks/{digest}.png" and asset["sha256"] == digest
    assert (asset["width_px"], asset["height_px"], asset["byte_size"]) == (2400, 3600, len(data))
    assert (asset["placement"], asset["source"]) == ("front", "admin")
    assert bucket.keys() == [f"artworks/{digest}.png"]  # the staging object is gone
    assert await _status(db, grant["grant_id"]) == GrantStatus.FINALIZED
    latest = await artwork_service.latest_for_placement(db, uuid.UUID(v), "front")
    assert str(latest.id) == asset["id"]


async def test_finalize_is_idempotent(client, admin_headers, bucket):
    v = await _product(client, admin_headers)
    grant = await _uploaded(client, admin_headers, bucket, v, imagefiles.png())
    first = await _finalize(client, admin_headers, grant["grant_id"])
    again = await _finalize(client, admin_headers, grant["grant_id"])
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json()["id"] == again.json()["id"]


async def test_reuploading_the_current_bytes_creates_no_new_revision(client, admin_headers, bucket):
    v = await _product(client, admin_headers)
    data = imagefiles.png()
    one = await _uploaded(client, admin_headers, bucket, v, data)
    first = await _finalize(client, admin_headers, one["grant_id"])
    two = await _uploaded(client, admin_headers, bucket, v, data)
    second = await _finalize(client, admin_headers, two["grant_id"])
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]
    assert bucket.keys("uploads/") == []  # the duplicate staging copy is still cleaned up


async def test_reverting_via_grants_becomes_the_current_artwork(client, admin_headers, db, bucket):
    v = await _product(client, admin_headers)
    x, y = imagefiles.png(tag=b"X"), imagefiles.png(tag=b"Y")
    ids = []
    for data in (x, y, x):
        g = await _uploaded(client, admin_headers, bucket, v, data)
        r = await _finalize(client, admin_headers, g["grant_id"])
        assert r.status_code == 201
        ids.append(r.json()["id"])
    assert len(set(ids)) == 3
    latest = await artwork_service.latest_for_placement(db, uuid.UUID(v), "front")
    assert str(latest.id) == ids[2]


async def test_pdf_finalizes_without_pixel_size(client, admin_headers, bucket):
    v = await _product(client, admin_headers)
    g = await _uploaded(client, admin_headers, bucket, v, imagefiles.pdf(), "application/pdf")
    r = await _finalize(client, admin_headers, g["grant_id"])
    assert r.status_code == 201 and r.json()["width_px"] is None


# --- finalize refuses what it must --------------------------------------------------------------


async def test_finalize_before_the_upload_is_retryable(client, admin_headers, db, bucket):
    v = await _product(client, admin_headers)
    g = (await _grant(client, admin_headers, v)).json()
    early = await _finalize(client, admin_headers, g["grant_id"])
    assert early.status_code == 409 and early.json()["error"]["code"] == "upload_missing"
    assert await _status(db, g["grant_id"]) == GrantStatus.PENDING
    bucket.put(g["storage_key"], imagefiles.png())
    assert (await _finalize(client, admin_headers, g["grant_id"])).status_code == 201


@pytest.mark.parametrize(
    ("data", "content_type", "message"),
    [
        (b"MZ\x90\x00 definitely not a png", "image/png", "does not match"),
        (imagefiles.png(640, 480), "image/png", "too small to print"),
        (imagefiles.png(40000, 2000), "image/png", "too large"),
        (imagefiles.png(), "image/jpeg", "does not match"),
        (b"", "image/png", "empty"),
    ],
)
async def test_unacceptable_bytes_are_rejected_deleted_and_final(
    client, admin_headers, db, bucket, data, content_type, message
):
    v = await _product(client, admin_headers)
    g = await _uploaded(client, admin_headers, bucket, v, data, content_type)
    r = await _finalize(client, admin_headers, g["grant_id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "artwork_rejected"
    assert message in r.json()["error"]["message"]
    assert bucket.keys() == []  # nothing left behind, nothing promoted to artworks/
    assert await _status(db, g["grant_id"]) == GrantStatus.REJECTED
    again = await _finalize(client, admin_headers, g["grant_id"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "grant_rejected"


async def test_oversize_object_is_rejected_from_its_size_alone(
    client, admin_headers, bucket, monkeypatch
):
    monkeypatch.setattr(r2, "MAX_BYTES", 1024)
    v = await _product(client, admin_headers)
    g = await _uploaded(client, admin_headers, bucket, v, imagefiles.png(tag=b"x" * 2048))
    r = await _finalize(client, admin_headers, g["grant_id"])
    assert r.status_code == 422 and "too large" in r.json()["error"]["message"]


async def test_object_swapped_after_the_size_check_is_caught(client, admin_headers, db, bucket):
    v = await _product(client, admin_headers)
    g = await _uploaded(client, admin_headers, bucket, v, imagefiles.png())
    # Someone reuses the signed URL to overwrite the object right after we stat it.
    bucket.after_head = lambda key: bucket.put(key, b"MZ evil payload", "image/png")
    r = await _finalize(client, admin_headers, g["grant_id"])
    assert r.status_code == 422 and "changed while" in r.json()["error"]["message"]
    assert bucket.keys("artworks/") == []


async def test_object_swapped_between_hashing_and_copying_is_caught(
    client, admin_headers, db, bucket
):
    v = await _product(client, admin_headers)
    g = await _uploaded(client, admin_headers, bucket, v, imagefiles.png())
    bucket.after_hash = lambda key: bucket.put(key, b"MZ evil payload", "image/png")
    r = await _finalize(client, admin_headers, g["grant_id"])
    assert r.status_code == 422 and "changed while" in r.json()["error"]["message"]
    assert bucket.keys("artworks/") == []  # the copy was refused, so evil bytes never got a key
    assert await _status(db, g["grant_id"]) == GrantStatus.REJECTED


async def test_late_finalize_expires_the_grant_and_deletes_the_object(
    client, admin_headers, db, bucket
):
    v = await _product(client, admin_headers)
    g = await _uploaded(client, admin_headers, bucket, v, imagefiles.png())
    row = (await db.execute(select(UploadGrant))).scalar_one()
    row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db.flush()
    r = await _finalize(client, admin_headers, g["grant_id"])
    assert r.status_code == 410 and r.json()["error"]["code"] == "grant_expired"
    assert await _status(db, g["grant_id"]) == GrantStatus.EXPIRED
    assert bucket.keys() == []


async def test_storage_outage_during_finalize_is_a_503_and_leaves_the_grant_pending(
    client, admin_headers, db, bucket
):
    v = await _product(client, admin_headers)
    g = await _uploaded(client, admin_headers, bucket, v, imagefiles.png())
    bucket.head_error = StorageUnavailableError()
    r = await _finalize(client, admin_headers, g["grant_id"])
    assert r.status_code == 503 and r.json()["error"]["code"] == "storage_unavailable"
    assert await _status(db, g["grant_id"]) == GrantStatus.PENDING
    bucket.head_error = None
    assert (await _finalize(client, admin_headers, g["grant_id"])).status_code == 201


# --- issuing grants ------------------------------------------------------------------------


async def test_grant_rejects_unknown_products_bad_types_and_non_admins(
    client, admin_headers, customer_headers, bucket
):
    v = await _product(client, admin_headers)
    ghost = await _grant(client, admin_headers, str(uuid.uuid4()))
    assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "product_not_found"
    bad = await _grant(client, admin_headers, v, "application/x-msdownload")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "artwork_rejected"
    body = {"product_id": v, "placement": "front", "content_type": "image/png", "filename": "a.png"}
    assert (await client.post(f"{P}/media/upload-grant", json=body)).status_code == 401
    assert (
        await client.post(f"{P}/media/upload-grant", json=body, headers=customer_headers)
    ).status_code == 403
    missing = {"placement": "front", "content_type": "image/png", "filename": "a.png"}
    assert (
        await client.post(f"{P}/media/upload-grant", json=missing, headers=admin_headers)
    ).status_code == 422


async def test_finalize_requires_admin_and_a_real_grant(
    client, admin_headers, customer_headers, bucket
):
    url = f"{P}/media/upload-grant/{uuid.uuid4()}/finalize"
    assert (await client.post(url)).status_code == 401
    assert (await client.post(url, headers=customer_headers)).status_code == 403
    r = await client.post(url, headers=admin_headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "grant_not_found"


async def test_issuing_a_grant_expires_abandoned_ones_and_removes_their_objects(
    client, admin_headers, db, bucket
):
    v = await _product(client, admin_headers)
    abandoned = await _uploaded(client, admin_headers, bucket, v, imagefiles.png())
    row = (await db.execute(select(UploadGrant))).scalar_one()
    row.expires_at = datetime.now(UTC) - timedelta(minutes=5)
    await db.flush()

    fresh = await _grant(client, admin_headers, v)
    assert fresh.status_code == 200
    assert await _status(db, abandoned["grant_id"]) == GrantStatus.EXPIRED
    assert abandoned["storage_key"] not in bucket.objects


async def test_unconfigured_storage_is_a_503_that_names_nothing(client, admin_headers, monkeypatch):
    for name in ("R2_ENDPOINT", "R2_BUCKET", "R2_ACCESS_KEY", "R2_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    v = await _product(client, admin_headers)
    r = await _grant(client, admin_headers, v)
    assert r.status_code == 503 and "R2_" not in r.text


async def test_finalize_unknown_grant_raises_in_the_service(db, bucket):
    with pytest.raises(GrantNotFoundError):
        await artwork_service.finalize_grant(db, uuid.uuid4())


async def test_a_finalized_grant_leaves_exactly_one_asset_per_revision(
    client, admin_headers, db, bucket
):
    v = await _product(client, admin_headers)
    g = await _uploaded(client, admin_headers, bucket, v, imagefiles.png())
    await _finalize(client, admin_headers, g["grant_id"])
    await _finalize(client, admin_headers, g["grant_id"])
    rows = (await db.execute(select(ArtworkAsset))).scalars().all()
    assert len(rows) == 1
