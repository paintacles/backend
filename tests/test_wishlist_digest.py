"""The weekly "back in stock" email: restocks are noticed by the availability sync, one digest per
customer per week goes out in the Saturday window, and it never tells anyone twice."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import select, update

from domains.catalog import printify_sync
from domains.catalog import service as catalog_service
from domains.customers.models import Customer
from domains.ops.models import TaskOutbox
from domains.wishlist import digest
from domains.wishlist.models import WishlistItem
from tests.rewards_support import C, customer
from tests.test_cart_quote_checkout import _product
from tests.test_wishlist import saved, set_attrs

SATURDAY_NOON = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)  # a Saturday
PREFS = f"{C}/me/email-preferences"


async def verified_shopper(client, db):
    h, cid, email = await customer(client, marketing=False)
    await db.execute(
        update(Customer).where(Customer.id == cid).values(email_verified_at=SATURDAY_NOON)
    )
    await db.flush()
    db.expire_all()
    return h, cid, email


async def restock(db, variant_id: str, at: datetime = SATURDAY_NOON - timedelta(days=2)):
    """Make a saved copy count as back in stock, as the availability sync does."""
    await db.execute(
        update(WishlistItem)
        .where(WishlistItem.variant_id == UUID(variant_id))
        .values(restocked_at=at)
    )
    await db.flush()
    db.expire_all()


async def digests(db, to_email=None):
    rows = (
        await db.execute(select(TaskOutbox).where(TaskOutbox.task_name == "notify.send_email"))
    ).scalars()
    found = [r.payload for r in rows if r.payload["template"] == "wishlist_digest"]
    return found if to_email is None else [m for m in found if m["to_email"] == to_email]


async def sweep(db, at=SATURDAY_NOON, limit=None) -> dict:
    report = await digest.run(db, at, limit)
    await db.flush()
    return report


# -- who is emailed, and when ---------------------------------------------------------------------


async def test_a_saved_item_that_is_back_is_emailed_once(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    h, _, email = await verified_shopper(client, db)
    await saved(client, h, vid)
    await restock(db, vid)
    assert (await sweep(db))["wishlist_digests"] == 1
    (mail,) = await digests(db, email)
    assert mail["subject"] == "Back in stock: 1 item you saved"
    assert "Tee" in mail["text"] and "Stop these emails" in mail["text"]
    assert (await sweep(db))["wishlist_digests"] == 0
    assert len(await digests(db, email)) == 1


async def test_nothing_goes_out_outside_the_saturday_window(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    h, _, email = await verified_shopper(client, db)
    await saved(client, h, vid)
    await restock(db, vid)
    for at in (
        SATURDAY_NOON.replace(hour=9),
        SATURDAY_NOON.replace(hour=16),
        SATURDAY_NOON + timedelta(days=1),
        SATURDAY_NOON - timedelta(days=1),
    ):
        report = await sweep(db, at)
        assert report["skipped"] == "not_digest_window"
    assert await digests(db, email) == []
    assert (await sweep(db, SATURDAY_NOON.replace(hour=10)))["wishlist_digests"] == 1


async def test_an_item_that_never_went_out_of_stock_is_not_announced(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    h, _, email = await verified_shopper(client, db)
    await saved(client, h, vid)
    assert (await sweep(db))["wishlist_digests"] == 0
    assert await digests(db, email) == []


async def test_an_item_that_went_out_again_before_the_email_is_not_offered(
    client, admin_headers, db
):
    _, (vid,) = await _product(client, admin_headers)
    h, _, email = await verified_shopper(client, db)
    await saved(client, h, vid)
    await restock(db, vid)
    await set_attrs(db, vid, provider_available=False)
    assert (await sweep(db))["wishlist_digests"] == 0
    assert await digests(db, email) == []
    item = (await db.execute(select(WishlistItem))).scalar_one()
    assert item.notified_at is not None  # waits for the next real restock


async def test_a_new_restock_after_the_email_is_announced_again(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    h, _, email = await verified_shopper(client, db)
    await saved(client, h, vid)
    await restock(db, vid, SATURDAY_NOON - timedelta(days=9))
    await sweep(db, SATURDAY_NOON - timedelta(days=7))
    await restock(db, vid, SATURDAY_NOON - timedelta(days=1))
    assert (await sweep(db))["wishlist_digests"] == 1
    assert len(await digests(db, email)) == 2


async def test_only_six_items_are_shown_with_a_see_all_link(client, admin_headers, db):
    _, vids = await _product(client, admin_headers, variants=8)
    h, _, email = await verified_shopper(client, db)
    for vid in vids:
        await saved(client, h, vid)
        await restock(db, vid)
    await sweep(db)
    (mail,) = await digests(db, email)
    assert mail["subject"] == "Back in stock: 8 items you saved"
    assert mail["text"].count("/account/wishlist?variant=") == 6  # six items, not eight
    assert "and 2 more" in mail["text"]
    assert "See all 8 items" in mail["html"]
    # all eight were marked, so the two hidden ones are not sent next hour
    assert (await sweep(db))["wishlist_digests"] == 0


async def test_a_customer_who_turned_the_alerts_off_gets_nothing_and_is_not_retried(
    client, admin_headers, db
):
    _, (vid,) = await _product(client, admin_headers)
    h, _, email = await verified_shopper(client, db)
    await saved(client, h, vid)
    await client.patch(PREFS, json={"wishlist_alerts": False}, headers=h)
    await restock(db, vid)
    await sweep(db)
    assert await digests(db, email) == []
    item = (await db.execute(select(WishlistItem))).scalar_one()
    assert item.notified_at is not None


async def test_the_unsubscribe_link_in_the_digest_turns_off_only_the_digest(
    client, admin_headers, db, monkeypatch
):
    monkeypatch.setenv("API_BASE_URL", "https://api.example.com")
    _, (vid,) = await _product(client, admin_headers)
    h, _, email = await verified_shopper(client, db)
    await client.patch(PREFS, json={"marketing": True, "reviews": True}, headers=h)
    await saved(client, h, vid)
    await restock(db, vid)
    await sweep(db)
    (mail,) = await digests(db, email)
    assert mail["unsubscribe_url"].startswith(
        "https://api.example.com/api/v1/email/unsubscribe?token="
    )
    link = mail["text"].split("Stop these emails: ")[1].split()[0]
    token = link.split("token=")[1]
    assert (await client.post(f"/api/v1/email/unsubscribe?token={token}")).status_code == 200
    prefs = (await client.get(PREFS, headers=h)).json()
    assert prefs["wishlist_alerts"] is False
    assert (
        prefs["marketing"] is True and prefs["reviews"] is True and prefs["order_updates"] is True
    )


async def test_unverified_and_deleted_accounts_are_skipped(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    h, cid, email = await customer(client, marketing=False)  # email never verified
    await saved(client, h, vid)
    await restock(db, vid)
    assert (await sweep(db))["wishlist_digests"] == 0
    await db.execute(
        update(Customer)
        .where(Customer.id == cid)
        .values(email_verified_at=SATURDAY_NOON, deleted_at=SATURDAY_NOON)
    )
    await db.flush()
    db.expire_all()
    assert (await sweep(db))["wishlist_digests"] == 0
    assert await digests(db, email) == []


async def test_a_batch_limit_spreads_customers_across_runs(client, admin_headers, db):
    _, (vid,) = await _product(client, admin_headers)
    mails = []
    for _ in range(3):
        h, _, email = await verified_shopper(client, db)
        await saved(client, h, vid)
        mails.append(email)
    await restock(db, vid)
    assert (await sweep(db, limit=2))["wishlist_digests"] == 2
    assert (await sweep(db, limit=2))["wishlist_digests"] == 1
    assert (await sweep(db, limit=2))["wishlist_digests"] == 0
    assert sorted(m["to_email"] for m in await digests(db)) == sorted(mails)


async def test_the_digest_uses_the_smallest_picture_available(client, admin_headers, db):
    from domains.catalog.image_service import thumbnail_url

    renditions = [
        {"width": 1024, "height": 1024, "url": "https://cdn.example.com/1024.webp"},
        {"width": 320, "height": 320, "url": "https://cdn.example.com/320.webp"},
    ]
    assert (
        thumbnail_url(renditions, "https://cdn.example.com/o.png")
        == "https://cdn.example.com/320.webp"
    )
    assert thumbnail_url([], "https://cdn.example.com/o.png") == "https://cdn.example.com/o.png"
    assert thumbnail_url(None, None) is None


# -- the availability sync notices a restock ------------------------------------------------------


RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)


@pytest.fixture
def raw():
    return json.loads(RAW.read_text())


def _flip(payload: dict, provider_variant_id, **flags) -> dict:
    changed = json.loads(json.dumps(payload))
    next(v for v in changed["variants"] if v["id"] == provider_variant_id).update(flags)
    return changed


async def test_the_sync_stamps_a_saved_variant_only_when_it_comes_back(db, raw):
    from domains.customers.models import Customer as C_

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    await printify_sync.apply_availability_sync(
        db, product, raw
    )  # first sync: nothing is a restock
    product = await catalog_service.get_by_id(db, product.id)
    target = next(v for v in raw["variants"] if v["is_enabled"] and v.get("is_available", True))
    variant = next(
        v
        for v in product.variants
        if (v.attributes or {}).get("provider_variant_id") == str(target["id"])
    )
    owner = C_(
        email=f"w-{uuid.uuid4().hex[:6]}@example.com", password_hash="x", phone="+14155550100"
    )
    db.add(owner)
    await db.flush()
    item = WishlistItem(customer_id=owner.id, variant_id=variant.id)
    db.add(item)
    await db.flush()

    product = await catalog_service.get_by_id(db, product.id)
    await printify_sync.apply_availability_sync(db, product, raw)
    await db.refresh(item)
    assert item.restocked_at is None  # still available: nothing happened

    product = await catalog_service.get_by_id(db, product.id)
    await printify_sync.apply_availability_sync(
        db, product, _flip(raw, target["id"], is_available=False)
    )
    await db.refresh(item)
    assert item.restocked_at is None  # going out is not a restock

    product = await catalog_service.get_by_id(db, product.id)
    await printify_sync.apply_availability_sync(db, product, raw)  # and back
    await db.refresh(item)
    assert item.restocked_at is not None
