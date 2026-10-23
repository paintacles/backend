"""Public handles: `<slug>-<uid>`. The uid is the identity, the slug is only words.

A product or collection can be renamed any number of times and every link ever shared still
lands on it. A handle with no usable uid is a 404 that carries the slug's words as a search.
"""

import uuid

import pytest

from domains.catalog.models import Collection, Product
from shared import handles
from tests.support import map_variant
from tests.test_catalog_collections import _collection

P = "/api/v1/catalog"


# --- the helpers ---------------------------------------------------------------------------


def test_new_uids_have_the_promised_shape():
    seen = {handles.new_uid() for _ in range(2000)}
    assert len(seen) == 2000  # random, not sequential
    for uid in seen:
        assert len(uid) == handles.UID_LENGTH and set(uid) <= set(handles.ALPHABET)
        assert any(c in handles.DIGITS for c in uid) and any(c in handles.LETTERS for c in uid)
    assert not set("01ilo") & set(handles.ALPHABET)  # nothing that reads as another character


def test_parse_takes_the_uid_after_the_last_hyphen():
    assert handles.parse_uid("blue-mug-k3x9q2m7") == "k3x9q2m7"
    assert handles.parse_uid("k3x9q2m7") == "k3x9q2m7"  # a bare uid works too
    assert handles.parse_uid("Blue-Mug-K3X9Q2M7") == "k3x9q2m7"  # case does not matter
    assert handles.slug_part("blue-mug-k3x9q2m7") == "blue-mug"


@pytest.mark.parametrize(
    "handle",
    [
        "blue-mug",  # no uid at all
        "blue-mug-k3x9q2m",  # one character short
        "blue-mug-k3x9q2m77",  # one too long
        "blue-mug-k3x9q2mo",  # a character that is never issued
        "a-greatmug",  # eight letters is a word, not a uid: every uid has a digit
        "blue-mug_k3x9q2m7",  # wrong separator
        "",
    ],
)
def test_handles_without_a_usable_uid_are_not_looked_up(handle):
    assert handles.parse_uid(handle) is None


@pytest.mark.parametrize(
    ("handle", "expected"),
    [
        ("blue-mug-k3x9q2m7", "blue mug"),  # well formed but unknown: the uid is dropped
        ("blue-mug-k3x9q2m", "blue mug"),  # a mistyped uid is dropped too
        ("blue-mug", "blue mug"),  # nothing to drop
        ("a-greatmug", "a greatmug"),  # a plain word stays
        ("mug-500ml", "mug 500ml"),  # a size is not a uid
        ("k3x9q2m7", None),  # nothing left to search for
        ("---", None),
        ("Blue--Mug", "blue mug"),
    ],
)
def test_search_query_is_the_slugs_words(handle, expected):
    assert handles.search_query(handle) == expected


def test_search_query_is_capped():
    assert len(handles.search_query("word-" * 200 + "k3x9q2m7")) <= handles.SEARCH_QUERY_MAX


# --- products ------------------------------------------------------------------------------


async def _product(client, admin, slug="blue-mug", publish=True, title="Blue Mug"):
    r = await client.post(
        f"{P}/products",
        json={
            "slug": slug,
            "title": title,
            "variants": [{"sku": f"S-{slug}-{id(object())}", "title": "M", "price_minor": 1500}],
        },
        headers=admin,
    )
    assert r.status_code == 201, r.text[:300]
    product = r.json()
    if publish:
        await map_variant(client, admin, product["variants"][0]["id"])
        pub = await client.post(f"{P}/products/{product['id']}/publish", headers=admin)
        assert pub.status_code == 200
    return product


async def test_a_product_gets_a_uid_and_a_handle(client, admin_headers):
    product = await _product(client, admin_headers)
    assert len(product["uid"]) == handles.UID_LENGTH
    assert product["handle"] == f"blue-mug-{product['uid']}"


async def test_renaming_the_slug_keeps_every_old_link_working(client, admin_headers):
    product = await _product(client, admin_headers)
    old = product["handle"]
    r = await client.patch(
        f"{P}/products/{product['id']}", json={"slug": "ocean-mug"}, headers=admin_headers
    )
    assert r.status_code == 200
    assert r.json()["uid"] == product["uid"] and r.json()["handle"] == f"ocean-mug-{product['uid']}"

    for path in (old, r.json()["handle"], product["uid"], f"whatever-{product['uid']}"):
        got = await client.get(f"{P}/products/handle/{path}")
        assert got.status_code == 200, path
        assert got.json()["id"] == product["id"]
        assert got.json()["handle"] == r.json()["handle"]  # always the canonical handle
        store = await client.get(f"{P}/products/handle/{path}/storefront")
        assert store.status_code == 200 and store.json()["handle"] == r.json()["handle"]


async def test_the_uid_cannot_be_sent_or_changed(client, admin_headers, db):
    product = await _product(client, admin_headers)
    await client.patch(
        f"{P}/products/{product['id']}",
        json={"uid": "aaaaaaa2", "slug": "same-uid"},
        headers=admin_headers,
    )
    assert (await client.get(f"{P}/products/{product['id']}", headers=admin_headers)).json()[
        "uid"
    ] == product["uid"]

    row = await db.get(Product, uuid.UUID(product["id"]))
    with pytest.raises(ValueError, match="uid cannot be changed"):
        row.uid = "aaaaaaa2"


async def test_products_can_share_a_slug_and_stay_distinct(client, admin_headers):
    one = await _product(client, admin_headers, "same-words")
    two = await _product(client, admin_headers, "same-words")
    assert one["handle"] != two["handle"]
    for p in (one, two):
        got = await client.get(f"{P}/products/handle/{p['handle']}")
        assert got.json()["id"] == p["id"]


async def test_an_unknown_or_malformed_handle_is_a_404_with_a_search_to_run(client, admin_headers):
    product = await _product(client, admin_headers)
    for handle, query in (
        ("blue-mug", "blue mug"),  # no uid
        ("blue-mug-k3x9q2m7", "blue mug"),  # a uid nobody has
        ("blue-mug-k3x9q2", "blue mug"),  # a mangled uid
        ("blue-mug-k3x9q2m!", "blue mug"),  # punctuation in the uid
    ):
        r = await client.get(f"{P}/products/handle/{handle}")
        assert r.status_code == 404, handle
        err = r.json()["error"]
        assert err["code"] == "product_not_found"
        assert err["meta"]["search_query"] == query, handle
    store = await client.get(f"{P}/products/handle/blue-mug/storefront")
    assert store.status_code == 404 and store.json()["error"]["meta"]["search_query"] == "blue mug"
    # The 404 already carries the related products, so the page can say "this does not
    # exist, but here are some like it" without a second request.
    missing = (await client.get(f"{P}/products/handle/blue-mug-k3x9q2m7")).json()["error"]["meta"]
    assert [p["id"] for p in missing["related"]] == [product["id"]]
    assert missing["related"][0]["handle"] == product["handle"]
    assert "cost" not in str(missing["related"][0]).lower()  # the public view, nothing internal


async def test_a_hidden_product_looks_exactly_like_a_missing_one(client, admin_headers):
    draft = await _product(client, admin_headers, "secret-mug", publish=False)
    r = await client.get(f"{P}/products/handle/{draft['handle']}")
    missing = await client.get(f"{P}/products/handle/secret-mug-k3x9q2m7")
    assert r.status_code == missing.status_code == 404
    assert r.json()["error"]["code"] == missing.json()["error"]["code"]
    # Not even the related list gives a draft away: the same answer as for a made-up handle.
    assert r.json()["error"]["meta"] == missing.json()["error"]["meta"]
    assert r.json()["error"]["meta"] == {"search_query": "secret mug", "related": []}
    seen = await client.get(f"{P}/products/handle/{draft['handle']}", headers=admin_headers)
    assert seen.status_code == 200  # an admin can still open a draft


async def test_suggestions_carry_the_handle(client, admin_headers):
    product = await _product(client, admin_headers)
    r = await client.get(f"{P}/suggest", params={"q": "blue"})
    assert r.status_code == 200
    shown = [{k: item[k] for k in ("title", "slug", "handle")} for item in r.json()["products"]]
    assert {"title": "Blue Mug", "slug": "blue-mug", "handle": product["handle"]} in shown


# --- collections ---------------------------------------------------------------------------


async def test_collections_have_handles_too(client, admin_headers, db):
    coll = await _collection(client, admin_headers, slug="summer-picks")
    assert coll["handle"] == f"summer-picks-{coll['uid']}"
    got = await client.get(f"{P}/collections/handle/{coll['handle']}", headers=admin_headers)
    assert got.status_code == 200 and got.json()["id"] == coll["id"]

    miss = await client.get(f"{P}/collections/handle/summer-picks")
    assert miss.status_code == 404
    assert miss.json()["error"]["code"] == "collection_not_found"
    assert miss.json()["error"]["meta"]["search_query"] == "summer picks"

    row = await db.get(Collection, uuid.UUID(coll["id"]))
    with pytest.raises(ValueError, match="uid cannot be changed"):
        row.uid = "aaaaaaa2"


async def test_related_products_are_live_only_and_do_not_pollute_the_search_log(
    client, admin_headers
):
    live = await _product(client, admin_headers, "red-mug", title="Red Mug")
    await _product(client, admin_headers, "red-mug-draft", publish=False, title="Red Mug Draft")
    meta = (await client.get(f"{P}/products/handle/red-mug")).json()["error"]["meta"]
    assert [p["id"] for p in meta["related"]] == [live["id"]]
    insights = await client.get(f"{P}/search/insights", headers=admin_headers)
    assert insights.status_code == 200
    assert "red mug" not in str(insights.json())  # a dead link is not a shopper's search


async def test_no_words_means_no_search_and_no_related(client):
    r = await client.get(f"{P}/products/handle/k3x9q2m7")
    assert r.status_code == 404
    assert r.json()["error"]["meta"] == {"search_query": None, "related": []}
