"""Collection pictures: a banner for the collection's page and a card for the home and
collections pages. Each is set by an admin, resized by the same sweep as product images, and
falls back (card to the first product's picture, banner to the card) so a page is rarely bare.
"""

import uuid

from sqlalchemy import select

from domains.catalog import image_service
from domains.catalog.models import CollectionImage
from tests.test_catalog_audit import one, rows
from tests.test_catalog_collections import _add, _c, _collection, _product_api, _rule
from tests.test_image_renditions import HOST, _jpeg

P = "/api/v1/catalog"


def _url(name: str = "banner.jpg") -> str:
    return f"https://{HOST}/{name}"


async def _put(client, admin, cid, slot, url=None, alt="A calm sea", **extra):
    body = {"url": url or _url(f"{slot}.jpg"), "alt": alt, **extra}
    return await client.put(f"{P}/collections/{cid}/images/{slot}", json=body, headers=admin)


async def _with_picture(client, admin, name: str):
    """A live product with one picture, so it can stand in for a collection."""
    product = await _product_api(client, admin)
    added = await client.post(
        f"{P}/products/{product['id']}/images",
        json={"url": _url(name), "alt": f"{name} alt"},
        headers=admin,
    )
    assert added.status_code == 201, added.text[:300]
    return product


# --- setting and clearing ---------------------------------------------------------------------


async def test_a_new_collection_has_no_pictures(client, admin_headers):
    coll = await _collection(client, admin_headers)
    assert coll["banner"] is None and coll["card"] is None


async def test_set_a_banner_and_a_card(client, admin_headers, source, stored, db):
    coll = await _collection(client, admin_headers)
    banner = await _put(client, admin_headers, coll["id"], "banner", alt="Wide shot")
    assert banner.status_code == 200, banner.text[:300]
    assert banner.json()["banner"] == {
        "slot": "banner",
        "url": _url("banner.jpg"),
        "alt": "Wide shot",
        "width": None,
        "height": None,
        "renditions": [],  # not yet: show `url`
        "thumbhash": None,
        "source": "own",
    }
    card = await _put(client, admin_headers, coll["id"], "card", alt="Tile")
    assert card.json()["card"]["source"] == "own" and card.json()["banner"]["alt"] == "Wide shot"
    public = await client.get(f"{P}/collections/handle/{coll['handle']}", headers=admin_headers)
    assert public.json()["banner"]["url"] == _url("banner.jpg")
    assert public.json()["card"]["url"] == _url("card.jpg")


async def test_alt_text_is_required_and_the_url_must_be_an_allowed_https_image(
    client,
    admin_headers,
    source,
):
    coll = await _collection(client, admin_headers)
    for bad in (
        {"url": _url()},
        {"url": _url(), "alt": ""},
        {"url": _url(), "alt": "   "},
        {"url": _url(), "alt": "x" * 256},
        {"alt": "ok"},
        {"url": f"http://{HOST}/a.jpg", "alt": "ok"},
        {"url": "https://elsewhere.example.net/a.jpg", "alt": "ok"},
    ):
        r = await client.put(
            f"{P}/collections/{coll['id']}/images/card", json=bad, headers=admin_headers
        )
        assert r.status_code == 422, bad


async def test_an_unknown_slot_and_an_unknown_collection(client, admin_headers, source):
    coll = await _collection(client, admin_headers)
    assert (await _put(client, admin_headers, coll["id"], "poster")).status_code == 422
    ghost = await _put(client, admin_headers, uuid.uuid4(), "card")
    assert ghost.status_code == 404 and ghost.json()["error"]["code"] == "collection_not_found"
    gone = await client.delete(f"{P}/collections/{uuid.uuid4()}/images/card", headers=admin_headers)
    assert gone.status_code == 404


async def test_only_admins_may_change_pictures(client, admin_headers, customer_headers, source):
    coll = await _collection(client, admin_headers)
    url = f"{P}/collections/{coll['id']}/images/card"
    body = {"url": _url(), "alt": "x"}
    assert (await client.put(url, json=body)).status_code == 401
    assert (await client.put(url, json=body, headers=customer_headers)).status_code == 403
    assert (await client.delete(url)).status_code == 401
    assert (await client.delete(url, headers=customer_headers)).status_code == 403


async def test_replacing_a_picture_starts_its_resizing_over(
    client,
    admin_headers,
    source,
    stored,
    db,
):
    coll = await _collection(client, admin_headers)
    source.put("one.jpg", _jpeg(2000, 1000))
    source.put("two.jpg", _jpeg(1200, 600))
    await _put(client, admin_headers, coll["id"], "banner", url=_url("one.jpg"))
    assert (await image_service.process_pending(db))["ready"] == 1
    ready = (await client.get(f"{P}/collections/{coll['id']}", headers=admin_headers)).json()[
        "banner"
    ]
    assert ready["width"] == 2000 and len(ready["renditions"]) == 4
    assert ready["thumbhash"]

    replaced = (await _put(client, admin_headers, coll["id"], "banner", url=_url("two.jpg"))).json()
    assert replaced["banner"]["url"] == _url("two.jpg")
    assert replaced["banner"]["renditions"] == [] and replaced["banner"]["width"] is None
    assert replaced["banner"]["thumbhash"] is None  # the old picture's preview is gone
    assert (await image_service.process_pending(db))["ready"] == 1
    again = (await client.get(f"{P}/collections/{coll['id']}", headers=admin_headers)).json()[
        "banner"
    ]
    assert again["width"] == 1200 and again["thumbhash"]
    count = await db.scalar(
        select(CollectionImage.id)
        .where(CollectionImage.collection_id == uuid.UUID(coll["id"]))
        .limit(1)
    )
    assert count is not None
    assert len((await db.execute(select(CollectionImage))).scalars().all()) == 1  # one row per slot


async def test_removing_a_picture_is_idempotent_and_the_fallback_returns(
    client,
    admin_headers,
    source,
):
    coll = await _collection(client, admin_headers)
    product = await _with_picture(client, admin_headers, "member.jpg")
    await _add(client, admin_headers, coll["id"], product["id"])
    await _put(client, admin_headers, coll["id"], "card")
    assert (await client.get(f"{P}/collections/{coll['id']}")).json()["card"]["source"] == "own"
    for _ in range(2):
        r = await client.delete(f"{P}/collections/{coll['id']}/images/card", headers=admin_headers)
        assert r.status_code == 204
    back = (await client.get(f"{P}/collections/{coll['id']}")).json()
    assert back["card"]["source"] == "product" and back["card"]["url"] == _url("member.jpg")


# --- fallbacks ----------------------------------------------------------------------------------


async def test_the_card_falls_back_to_the_first_products_picture(client, admin_headers, source):
    coll = await _collection(client, admin_headers)
    first = await _with_picture(client, admin_headers, "first.jpg")
    second = await _with_picture(client, admin_headers, "second.jpg")
    await _add(client, admin_headers, coll["id"], second["id"], position=5)
    await _add(client, admin_headers, coll["id"], first["id"], position=1)
    got = (await client.get(f"{P}/collections/handle/{coll['handle']}")).json()
    assert got["card"]["source"] == "product" and got["card"]["url"] == _url("first.jpg")
    assert got["card"]["alt"] == "first.jpg alt"
    assert got["banner"]["source"] == "product" and got["banner"]["url"] == _url("first.jpg")


async def test_the_banner_falls_back_to_the_card_before_any_product(client, admin_headers, source):
    coll = await _collection(client, admin_headers)
    product = await _with_picture(client, admin_headers, "member.jpg")
    await _add(client, admin_headers, coll["id"], product["id"])
    await _put(client, admin_headers, coll["id"], "card", alt="Tile")
    got = (await client.get(f"{P}/collections/{coll['id']}", headers=admin_headers)).json()
    assert got["card"]["source"] == "own"
    assert got["banner"]["source"] == "card" and got["banner"]["url"] == _url("card.jpg")
    await _put(client, admin_headers, coll["id"], "banner", alt="Wide")
    assert (await client.get(f"{P}/collections/{coll['id']}")).json()["banner"]["source"] == "own"


async def test_a_rule_collection_falls_back_to_a_matching_product(client, admin_headers, source):
    coll = await _collection(client, admin_headers, _rule(_c("tag", "equals", "sea")))
    product = await _product_api(client, admin_headers, tags=["sea"])
    await client.post(
        f"{P}/products/{product['id']}/images",
        json={"url": _url("sea.jpg"), "alt": "sea"},
        headers=admin_headers,
    )
    got = (await client.get(f"{P}/collections/{coll['id']}", headers=admin_headers)).json()
    assert got["card"]["url"] == _url("sea.jpg")


async def test_products_that_are_not_live_never_lend_their_picture(client, admin_headers, source):
    coll = await _collection(client, admin_headers)
    draft = await _product_api(client, admin_headers, live=False)
    await client.post(
        f"{P}/products/{draft['id']}/images",
        json={"url": _url("draft.jpg"), "alt": "d"},
        headers=admin_headers,
    )
    await _add(client, admin_headers, coll["id"], draft["id"])
    got = (await client.get(f"{P}/collections/{coll['id']}", headers=admin_headers)).json()
    assert got["card"] is None and got["banner"] is None


async def test_the_collection_list_does_not_ask_the_database_once_per_collection(
    client,
    admin_headers,
    source,
    db,
):
    from sqlalchemy import event

    for _ in range(12):
        await _collection(client, admin_headers)
    own = await _collection(client, admin_headers)
    await _put(client, admin_headers, own["id"], "card")
    statements: list[str] = []
    engine = db.get_bind()
    sync_engine = getattr(engine, "sync_engine", engine)

    def count(conn, cursor, statement, *a):
        statements.append(statement)

    event.listen(sync_engine, "before_cursor_execute", count)
    try:
        r = await client.get(f"{P}/collections?page_size=50", headers=admin_headers)
    finally:
        event.remove(sync_engine, "before_cursor_execute", count)
    assert r.status_code == 200 and len(r.json()["items"]) == 13
    # empty collections each cost one fallback lookup, bounded by the page size
    assert len(statements) <= 13 + 12


# --- audit and cleanup ----------------------------------------------------------------------------


async def test_changes_are_audited(client, admin_headers, source, db):
    coll = await _collection(client, admin_headers)
    await _put(client, admin_headers, coll["id"], "banner", alt="Wide")
    row = await one(db, "collection_image_set", "collection", coll["id"])
    assert row.meta == {"slot": "banner", "alt": "Wide"}
    await client.delete(f"{P}/collections/{coll['id']}/images/banner", headers=admin_headers)
    await client.delete(f"{P}/collections/{coll['id']}/images/banner", headers=admin_headers)
    removed = await rows(db, "collection_image_removed")
    assert len(removed) == 1 and removed[0].meta == {"slot": "banner"}  # only a real removal


async def test_deleting_a_collection_removes_its_pictures(client, admin_headers, source, db):
    coll = await _collection(client, admin_headers)
    await _put(client, admin_headers, coll["id"], "card")
    r = await client.delete(f"{P}/collections/{coll['id']}", headers=admin_headers)
    assert r.status_code == 204
    left = (await db.execute(select(CollectionImage))).scalars().all()
    assert left == []
