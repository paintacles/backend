"""Direct uploads of collection, category and product photos/banners:
Validates untrusted bytes, deposits the raw source in R2 under images/catalog/,
and enqueues WebP rendition generation.
"""

import uuid
from io import BytesIO

from PIL import Image
from sqlalchemy import select

from domains.catalog import image_service, router
from domains.catalog.models import CollectionImage, ProductImage
from domains.ops.models import TaskOutbox
from tests.test_catalog_audit import one
from tests.test_catalog_collections import _collection, _product_api

P = "/api/v1/catalog"


def _jpeg_bytes(width: int = 800, height: int = 600) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (width, height), (120, 80, 200)).save(buf, "JPEG")
    return buf.getvalue()


def _file_payload(data: bytes, filename: str = "test.jpg", content_type: str = "image/jpeg"):
    return {"file": (filename, data, content_type)}


# --- collection image uploads -----------------------------------------------------------------


async def test_upload_collection_banner_and_card(client, admin_headers, source, stored, db):
    coll = await _collection(client, admin_headers)
    img_bytes = _jpeg_bytes(1200, 800)
    files = _file_payload(img_bytes, "banner.jpg")
    r = await client.post(
        f"{P}/collections/{coll['id']}/images/banner/upload",
        files=files,
        data={"alt": "Sunset on the dunes"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    banner = body["banner"]
    assert banner["slot"] == "banner"
    assert banner["source"] == "own"
    assert banner["alt"] == "Sunset on the dunes"
    assert "images/catalog/" in banner["url"]
    assert banner["renditions"] == []

    # Check DB row starts in pending status
    row = await db.scalar(
        select(CollectionImage).where(
            CollectionImage.collection_id == uuid.UUID(coll["id"]),
            CollectionImage.slot == "banner",
        )
    )
    assert row is not None
    assert row.rendition_status == "pending"

    # Check R2 storage got the source object
    key = image_service.r2.key_from_public_url(banner["url"])
    assert key in stored
    assert stored[key][1] == "image/jpeg"
    source.put(key, img_bytes)

    # Check audit log recorded the upload
    entry = await one(db, "collection_image_uploaded", "collection", coll["id"])
    assert entry.admin_id is not None
    assert entry.meta["slot"] == "banner"
    assert entry.meta["alt"] == "Sunset on the dunes"
    assert entry.meta["bytes"] == len(img_bytes)

    # Process renditions sweep
    outcomes = await image_service.process_pending(db)
    assert outcomes["ready"] >= 1

    # Re-fetch collection and verify renditions and thumbhash
    refreshed = (await client.get(f"{P}/collections/{coll['id']}", headers=admin_headers)).json()
    assert refreshed["banner"]["thumbhash"] is not None
    assert len(refreshed["banner"]["renditions"]) > 0

    await db.refresh(row)
    assert row.rendition_status == "ready"


async def test_collection_image_replacement_and_removal_enqueues_cleanup(
    client, admin_headers, source, stored, db
):
    coll = await _collection(client, admin_headers)
    first_bytes = _jpeg_bytes(800, 600)
    r1 = await client.post(
        f"{P}/collections/{coll['id']}/images/banner/upload",
        files=_file_payload(first_bytes, "first.jpg"),
        data={"alt": "First"},
        headers=admin_headers,
    )
    assert r1.status_code == 200
    first_key = image_service.r2.key_from_public_url(r1.json()["banner"]["url"])

    # Replace with second image
    second_bytes = _jpeg_bytes(900, 700)
    r2 = await client.post(
        f"{P}/collections/{coll['id']}/images/banner/upload",
        files=_file_payload(second_bytes, "second.jpg"),
        data={"alt": "Second"},
        headers=admin_headers,
    )
    assert r2.status_code == 200
    second_key = image_service.r2.key_from_public_url(r2.json()["banner"]["url"])
    assert first_key != second_key

    # Assert cleanup task is enqueued for first_key
    outbox = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.task_name == image_service.CLEANUP_TASK)
            )
        )
        .scalars()
        .all()
    )
    all_keys = [k for row in outbox for k in row.payload.get("keys", [])]
    assert first_key in all_keys

    # Now remove the banner slot
    del_r = await client.delete(
        f"{P}/collections/{coll['id']}/images/banner", headers=admin_headers
    )
    assert del_r.status_code == 204

    # Assert cleanup task is enqueued for second_key
    outbox2 = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.task_name == image_service.CLEANUP_TASK)
            )
        )
        .scalars()
        .all()
    )
    all_keys2 = [k for row in outbox2 for k in row.payload.get("keys", [])]
    assert second_key in all_keys2


async def test_collection_upload_validates_file_and_alt(client, admin_headers, source, stored):
    coll = await _collection(client, admin_headers)

    # Empty file
    r = await client.post(
        f"{P}/collections/{coll['id']}/images/banner/upload",
        files={"file": ("empty.jpg", b"", "image/jpeg")},
        data={"alt": "Alt"},
        headers=admin_headers,
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "image_rejected"

    # Fake file (corrupt magic bytes)
    r = await client.post(
        f"{P}/collections/{coll['id']}/images/banner/upload",
        files={"file": ("fake.jpg", b"not a real image", "image/jpeg")},
        data={"alt": "Alt"},
        headers=admin_headers,
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "image_rejected"

    # Blank alt
    r = await client.post(
        f"{P}/collections/{coll['id']}/images/banner/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "   "},
        headers=admin_headers,
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"

    # Alt too long
    r = await client.post(
        f"{P}/collections/{coll['id']}/images/banner/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "x" * 256},
        headers=admin_headers,
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


async def test_collection_upload_oversize_refused(
    client, admin_headers, source, stored, monkeypatch
):
    monkeypatch.setattr(router, "image_max_source_bytes", lambda: 500)
    coll = await _collection(client, admin_headers)
    r = await client.post(
        f"{P}/collections/{coll['id']}/images/banner/upload",
        files=_file_payload(b"x" * 600, "large.jpg"),
        data={"alt": "Alt"},
        headers=admin_headers,
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "file_too_large"


async def test_collection_upload_auth_enforced(client, source, stored):
    coll_id = str(uuid.uuid4())
    # Unauthenticated
    r = await client.post(
        f"{P}/collections/{coll_id}/images/banner/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Alt"},
    )
    assert r.status_code == 401


# --- category image uploads -------------------------------------------------------------------


async def test_upload_category_and_page_images(client, admin_headers, source, stored, db):
    # Create a category
    created = await client.post(
        f"{P}/categories",
        json={"name": "Posters", "slug": f"posters-{uuid.uuid4().hex[:6]}", "words": ["poster"]},
        headers=admin_headers,
    )
    assert created.status_code == 201
    cat_id = created.json()["id"]

    # Upload category banner
    r = await client.post(
        f"{P}/categories/{cat_id}/images/banner/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Posters hero"},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["banner"]["alt"] == "Posters hero"
    assert "images/catalog/" in r.json()["banner"]["url"]

    # Upload all-categories page card
    page_r = await client.post(
        f"{P}/categories/page/images/card/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "All categories card"},
        headers=admin_headers,
    )
    assert page_r.status_code == 200
    assert page_r.json()["card"]["alt"] == "All categories card"
    assert "images/catalog/" in page_r.json()["card"]["url"]


# --- product image uploads --------------------------------------------------------------------


async def test_upload_product_gallery_image(client, admin_headers, source, stored, db):
    product = await _product_api(client, admin_headers)
    r = await client.post(
        f"{P}/products/{product['id']}/images/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Back angle shot", "position": 1},
        headers=admin_headers,
    )
    assert r.status_code == 201
    image = r.json()
    assert image["alt"] == "Back angle shot"
    assert image["position"] == 1
    assert "images/catalog/" in image["url"]
    assert image["renditions"] == []

    # Check DB row starts in pending status
    row = await db.scalar(select(ProductImage).where(ProductImage.id == uuid.UUID(image["id"])))
    assert row is not None
    assert row.rendition_status == "pending"

    # Variant mismatch check
    count_before = len(stored)
    other_var = str(uuid.uuid4())
    r_bad = await client.post(
        f"{P}/products/{product['id']}/images/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Bad variant", "variant_id": other_var},
        headers=admin_headers,
    )
    assert r_bad.status_code == 422
    assert r_bad.json()["error"]["code"] == "image_variant_mismatch"
    # Ensure no orphaned object was written to R2 storage on validation failure
    assert len(stored) == count_before


async def test_upload_nonexistent_entity_does_not_store_to_r2(
    client, admin_headers, source, stored
):
    unknown_id = str(uuid.uuid4())

    # Product 404
    r_prod = await client.post(
        f"{P}/products/{unknown_id}/images/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Missing product"},
        headers=admin_headers,
    )
    assert r_prod.status_code == 404
    assert r_prod.json()["error"]["code"] == "product_not_found"
    assert len(stored) == 0

    # Collection 404
    r_coll = await client.post(
        f"{P}/collections/{unknown_id}/images/banner/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Missing collection"},
        headers=admin_headers,
    )
    assert r_coll.status_code == 404
    assert r_coll.json()["error"]["code"] == "collection_not_found"
    assert len(stored) == 0

    # Category 404
    r_cat = await client.post(
        f"{P}/categories/{unknown_id}/images/banner/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Missing category"},
        headers=admin_headers,
    )
    assert r_cat.status_code == 404
    assert r_cat.json()["error"]["code"] == "category_not_found"
    assert len(stored) == 0


async def test_product_upload_position_bounds_and_alt_normalization(
    client, admin_headers, source, stored
):
    product = await _product_api(client, admin_headers)

    # Negative position rejected before storing to R2
    r_neg = await client.post(
        f"{P}/products/{product['id']}/images/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Negative pos", "position": -1},
        headers=admin_headers,
    )
    assert r_neg.status_code == 422
    assert r_neg.json()["error"]["code"] == "validation_error"
    assert len(stored) == 0

    # Overflowing position rejected before storing to R2
    r_overflow = await client.post(
        f"{P}/products/{product['id']}/images/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Overflow pos", "position": 2147483648},
        headers=admin_headers,
    )
    assert r_overflow.status_code == 422
    assert r_overflow.json()["error"]["code"] == "validation_error"
    assert len(stored) == 0

    # Whitespace alt normalizes to None
    r_ws = await client.post(
        f"{P}/products/{product['id']}/images/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "   ", "position": 0},
        headers=admin_headers,
    )
    assert r_ws.status_code == 201
    assert r_ws.json()["alt"] is None


def test_asset_keys_recognizes_images_catalog_and_legacy_uploads(monkeypatch):
    monkeypatch.setenv("R2_PUBLIC_BASE", "https://cdn.example.com")
    prod_image = ProductImage(
        product_id=uuid.uuid4(),
        url="https://cdn.example.com/images/catalog/abc123.jpg",
        renditions=[{"url": "https://cdn.example.com/renditions/abc123/640.webp"}],
    )
    keys = image_service.asset_keys(prod_image)
    assert "images/catalog/abc123.jpg" in keys
    assert "renditions/abc123/640.webp" in keys

    legacy_image = ProductImage(
        product_id=uuid.uuid4(),
        url="https://cdn.example.com/uploads/catalog/legacy456.jpg",
        renditions=[],
    )
    legacy_keys = image_service.asset_keys(legacy_image)
    assert "uploads/catalog/legacy456.jpg" in legacy_keys


async def test_admin_can_update_product_image_alt_and_position(
    client, admin_headers, source, stored, db
):
    product = await _product_api(client, admin_headers)
    upload_res = await client.post(
        f"{P}/products/{product['id']}/images/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Original Alt", "position": 0},
        headers=admin_headers,
    )
    assert upload_res.status_code == 201
    image_id = upload_res.json()["id"]

    patch_res = await client.patch(
        f"{P}/products/{product['id']}/images/{image_id}",
        json={"alt": "New SEO Alt Text | Paintacles", "position": 3},
        headers=admin_headers,
    )
    assert patch_res.status_code == 200
    body = patch_res.json()
    assert body["alt"] == "New SEO Alt Text | Paintacles"
    assert body["position"] == 3

    # Check persistence in DB
    row = await db.get(ProductImage, uuid.UUID(image_id))
    assert row.alt == "New SEO Alt Text | Paintacles"
    assert row.position == 3


async def test_update_product_image_guards_and_errors(client, admin_headers, source, stored):
    product = await _product_api(client, admin_headers)
    upload_res = await client.post(
        f"{P}/products/{product['id']}/images/upload",
        files=_file_payload(_jpeg_bytes()),
        data={"alt": "Original", "position": 0},
        headers=admin_headers,
    )
    assert upload_res.status_code == 201
    image_id = upload_res.json()["id"]

    # 401 for unauthenticated
    unauth = await client.patch(
        f"{P}/products/{product['id']}/images/{image_id}",
        json={"alt": "Hacker alt"},
    )
    assert unauth.status_code == 401

    # 404 for unknown image_id
    missing_img = await client.patch(
        f"{P}/products/{product['id']}/images/{uuid.uuid4()}",
        json={"alt": "Missing img"},
        headers=admin_headers,
    )
    assert missing_img.status_code == 404
    assert missing_img.json()["error"]["code"] == "product_image_not_found"

    # 404 for unknown product_id
    missing_prod = await client.patch(
        f"{P}/products/{uuid.uuid4()}/images/{image_id}",
        json={"alt": "Missing prod"},
        headers=admin_headers,
    )
    assert missing_prod.status_code == 404
    assert missing_prod.json()["error"]["code"] == "product_not_found"

    # 422 for invalid variant mismatch
    bad_variant = await client.patch(
        f"{P}/products/{product['id']}/images/{image_id}",
        json={"variant_id": str(uuid.uuid4())},
        headers=admin_headers,
    )
    assert bad_variant.status_code == 422
    assert bad_variant.json()["error"]["code"] == "image_variant_mismatch"

    # 422 for alt exceeding 255 chars
    too_long = await client.patch(
        f"{P}/products/{product['id']}/images/{image_id}",
        json={"alt": "x" * 256},
        headers=admin_headers,
    )
    assert too_long.status_code == 422
    assert too_long.json()["error"]["code"] == "validation_error"
