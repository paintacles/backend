"""Direct-to-storage uploads for a product's print files: grant, upload, finalize.

Artwork belongs to a product and fills one print position (`placement`). Nothing about an
uploaded object is believed until finalize reads the stored bytes back.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from domains.admin.models import AdminAuditLog
from domains.catalog import artwork_service
from domains.catalog.artwork_models import ArtworkAsset, GrantStatus, UploadGrant
from tests import imagefiles
from tests.fake_r2 import FakeBucket
from tests.support import ADMIN_ID

P = "/api/v1/catalog"
GRANT = f"{P}/media/upload-grant"


@pytest.fixture
def bucket(monkeypatch):
    return FakeBucket().install(monkeypatch)


def png(tag: str):
    return imagefiles.png(tag=tag.encode() * 8)


async def make_product(client, admin) -> dict:
    slug = f"pg-{uuid.uuid4().hex[:8]}"
    made = await client.post(
        f"{P}/products",
        json={
            "slug": slug,
            "title": "Tee",
            "variants": [{"sku": f"S-{slug}", "title": "M", "price_minor": 100}],
        },
        headers=admin,
    )
    assert made.status_code == 201, made.text[:200]
    return made.json()


def body(product_id, placement="front", content_type="image/png", **extra) -> dict:
    return {
        "product_id": product_id,
        "placement": placement,
        "content_type": content_type,
        "filename": "a.png",
        **extra,
    }


async def finalize(client, admin, grant_id):
    return await client.post(f"{GRANT}/{grant_id}/finalize", headers=admin)


async def upload(client, admin, bucket, product_id, data, placement="front"):
    """Grant, 'upload from the browser', finalize. Returns the finalize response."""
    granted = await client.post(GRANT, json=body(product_id, placement), headers=admin)
    assert granted.status_code == 200, granted.text[:300]
    bucket.put(granted.json()["storage_key"], data, "image/png")
    return await finalize(client, admin, granted.json()["grant_id"])


# -- the request ----------------------------------------------------------------------------------


async def test_a_grant_describes_its_product_and_position(client, admin_headers, db, bucket):
    product = await make_product(client, admin_headers)
    r = await client.post(GRANT, json=body(product["id"], "back"), headers=admin_headers)
    assert r.status_code == 200
    out = r.json()
    assert (out["product_id"], out["placement"]) == (product["id"], "back")
    assert out["storage_key"].startswith("uploads/") and "owner_type" not in out
    row = (await db.execute(select(UploadGrant))).scalar_one()
    assert row.owner_type == "product" and row.placement == "back"
    assert row.status == GrantStatus.PENDING


async def test_a_grant_issued_for_a_variant_before_artwork_moved_to_products_is_refused(
    client, admin_headers, db, bucket
):
    """Pending grants from when variants could own artwork must not turn into artwork."""
    product = await make_product(client, admin_headers)
    legacy = UploadGrant(
        storage_key="uploads/legacy-variant-grant",
        owner_type="variant",
        owner_id=uuid.UUID(product["variants"][0]["id"]),
        content_type="image/png",
        created_by="admin:old",
        expires_at=datetime.now(UTC) + timedelta(minutes=30),
    )
    db.add(legacy)
    await db.flush()
    bucket.put(legacy.storage_key, png("legacy"), "image/png")
    r = await finalize(client, admin_headers, legacy.id)
    assert r.status_code == 409 and r.json()["error"]["code"] == "grant_rejected"
    assert "products now" in r.json()["error"]["message"]
    assert bucket.keys() == []  # the staged object is deleted
    assert (await db.execute(select(ArtworkAsset))).scalars().all() == []
    await db.refresh(legacy)
    assert legacy.status == GrantStatus.REJECTED


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: {k: v for k, v in b.items() if k != "product_id"},  # no product
        lambda b: {k: v for k, v in b.items() if k != "placement"},  # a product needs a position
        lambda b: {**b, "placement": "Front!"},
        lambda b: {**b, "placement": ""},
        lambda b: {**b, "placement": "x" * 33},
        lambda b: {**b, "placement": "../etc"},
    ],
)
async def test_a_malformed_grant_request_is_a_422_and_creates_nothing(
    client, admin_headers, db, mutate
):
    product = await make_product(client, admin_headers)
    r = await client.post(GRANT, json=mutate(body(product["id"])), headers=admin_headers)
    assert r.status_code == 422
    assert (await db.execute(select(UploadGrant))).scalars().all() == []


async def test_a_variant_is_no_longer_something_a_grant_can_be_for(client, admin_headers):
    product = await make_product(client, admin_headers)
    r = await client.post(
        GRANT,
        json={
            "variant_id": product["variants"][0]["id"],
            "placement": "front",
            "content_type": "image/png",
            "filename": "a.png",
        },
        headers=admin_headers,
    )
    assert r.status_code == 422  # it names a product


async def test_an_unknown_product_is_a_404_and_a_bad_type_a_422(client, admin_headers):
    missing = await client.post(GRANT, json=body(str(uuid.uuid4())), headers=admin_headers)
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "product_not_found"
    product = await make_product(client, admin_headers)
    bad = await client.post(
        GRANT, json=body(product["id"], content_type="application/zip"), headers=admin_headers
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "artwork_rejected"


async def test_only_an_admin_can_ask_for_one(client, admin_headers, customer_headers):
    product = await make_product(client, admin_headers)
    assert (await client.post(GRANT, json=body(product["id"]))).status_code == 401
    forbidden = await client.post(GRANT, json=body(product["id"]), headers=customer_headers)
    assert forbidden.status_code == 403


# -- finalize ----------------------------------------------------------------------------------


async def test_finalize_registers_the_file_at_its_position(client, admin_headers, db, bucket):
    product = await make_product(client, admin_headers)
    data = imagefiles.png(2400, 3600)
    done = await upload(client, admin_headers, bucket, product["id"], data)
    assert done.status_code == 201, done.text[:300]
    asset = done.json()
    assert (asset["placement"], asset["source"]) == ("front", "admin")
    assert (asset["width_px"], asset["height_px"], asset["byte_size"]) == (2400, 3600, len(data))
    assert asset["storage_key"].startswith("artworks/") and bucket.keys() == [asset["storage_key"]]

    current = await artwork_service.current_for_product(db, uuid.UUID(product["id"]))
    assert [(a.placement, str(a.id)) for a in current] == [("front", asset["id"])]
    detail = (await client.get(f"{P}/products/{product['id']}", headers=admin_headers)).json()
    assert detail["has_artwork"] is True
    assert [a["placement"] for a in detail["artwork"]] == ["front"]


async def test_positions_are_independent_and_the_newest_file_wins_per_position(
    client, admin_headers, db, bucket
):
    product = await make_product(client, admin_headers)
    front1 = (await upload(client, admin_headers, bucket, product["id"], png("f1"))).json()
    back = (await upload(client, admin_headers, bucket, product["id"], png("b1"), "back")).json()
    front2 = (await upload(client, admin_headers, bucket, product["id"], png("f2"))).json()
    assert len({front1["id"], back["id"], front2["id"]}) == 3
    current = await artwork_service.current_for_product(db, uuid.UUID(product["id"]))
    assert {a.placement: str(a.id) for a in current} == {"front": front2["id"], "back": back["id"]}


async def test_the_same_bytes_at_the_same_position_are_idempotent(client, admin_headers, bucket):
    product = await make_product(client, admin_headers)
    first = await upload(client, admin_headers, bucket, product["id"], png("same"))
    again = await upload(client, admin_headers, bucket, product["id"], png("same"))
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["id"] == first.json()["id"]
    other_position = await upload(client, admin_headers, bucket, product["id"], png("same"), "back")
    assert other_position.status_code == 201  # same bytes, other position: its own revision


async def test_finalizing_twice_returns_the_same_asset(client, admin_headers, bucket):
    product = await make_product(client, admin_headers)
    granted = (await client.post(GRANT, json=body(product["id"]), headers=admin_headers)).json()
    bucket.put(granted["storage_key"], png("twice"), "image/png")
    first = await finalize(client, admin_headers, granted["grant_id"])
    second = await finalize(client, admin_headers, granted["grant_id"])
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]


async def test_an_admin_upload_replaces_what_the_printify_sync_fetched(
    client, admin_headers, db, bucket
):
    product = await make_product(client, admin_headers)
    synced = await artwork_service.upload_asset(
        db,
        uuid.UUID(product["id"]),
        "front",
        png("from-printify"),
        "image/png",
        source="printify",
        meta={"printify_image_id": "img-1"},
    )
    done = await upload(client, admin_headers, bucket, product["id"], png("mine"))
    assert done.status_code == 201
    [current] = await artwork_service.current_for_product(db, uuid.UUID(product["id"]))
    assert current.source == "admin" and current.id != synced.id


async def test_a_file_that_is_not_what_it_claims_is_refused_and_the_grant_closed(
    client, admin_headers, db, bucket
):
    product = await make_product(client, admin_headers)
    granted = (await client.post(GRANT, json=body(product["id"]), headers=admin_headers)).json()
    bucket.put(granted["storage_key"], b"MZ\x90\x00 not a png at all", "image/png")
    r = await finalize(client, admin_headers, granted["grant_id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "artwork_rejected"
    row = (await db.execute(select(UploadGrant))).scalar_one()
    await db.refresh(row)
    assert row.status == GrantStatus.REJECTED
    assert bucket.keys() == []  # the staging object is gone
    assert (await db.execute(select(ArtworkAsset))).scalars().all() == []
    again = await finalize(client, admin_headers, granted["grant_id"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "grant_rejected"


async def test_a_swapped_object_fails_the_pinned_copy(client, admin_headers, bucket):
    product = await make_product(client, admin_headers)
    granted = (await client.post(GRANT, json=body(product["id"]), headers=admin_headers)).json()
    bucket.put(granted["storage_key"], png("honest"), "image/png")
    bucket.after_hash = lambda key: bucket.put(key, png("swapped"), "image/png")
    r = await finalize(client, admin_headers, granted["grant_id"])
    assert r.status_code == 422
    assert "changed while it was being checked" in r.json()["error"]["message"]


async def test_nothing_uploaded_yet_leaves_the_grant_pending(client, admin_headers, bucket):
    product = await make_product(client, admin_headers)
    granted = (await client.post(GRANT, json=body(product["id"]), headers=admin_headers)).json()
    early = await finalize(client, admin_headers, granted["grant_id"])
    assert early.status_code == 409 and early.json()["error"]["code"] == "upload_missing"
    bucket.put(granted["storage_key"], png("later"), "image/png")
    assert (await finalize(client, admin_headers, granted["grant_id"])).status_code == 201


# -- audit -------------------------------------------------------------------------------------


async def test_both_steps_are_audited_with_the_position(client, admin_headers, db, bucket):
    product = await make_product(client, admin_headers)
    done = await upload(client, admin_headers, bucket, product["id"], png("aud"), "back")
    assert done.status_code == 201
    rows = {
        r.action: r
        for r in (await db.execute(select(AdminAuditLog))).scalars()
        if r.action.startswith("artwork_upload_")
    }
    granted, finalized = rows["artwork_upload_granted"], rows["artwork_upload_finalized"]
    assert (granted.target_type, granted.target_id) == ("product", product["id"])
    assert granted.meta["placement"] == "back" and granted.admin_id == ADMIN_ID
    assert (finalized.target_type, finalized.target_id) == ("product", product["id"])
    assert finalized.meta["placement"] == "back" and finalized.meta["created"] is True
