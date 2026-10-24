"""The product views and the meta lists are described by real schemas, so a generated client can
type them. Three things are held here: the OpenAPI document has no untyped object in those
responses, the storefront view builder and its model list the same fields, and the model does not
drop or reject real data (an admin still gets the full product, a hand-made product still renders).
"""

import pytest

from domains.catalog import printify_sync
from domains.catalog.models import ProductImage
from domains.catalog.schemas import (
    PublicImage,
    PublicProductResponse,
    PublicVariant,
)
from main import app
from tests.search_support import P, product, variant

# Endpoints a storefront client is generated from.
TYPED = [
    ("GET", "/api/v1/catalog/products"),
    ("GET", "/api/v1/catalog/products/{product_id}"),
    ("GET", "/api/v1/catalog/products/handle/{handle}"),
    ("GET", "/api/v1/catalog/products/handle/{handle}/storefront"),
    ("GET", "/api/v1/catalog/collections/{collection_id}/products"),
    ("GET", "/api/v1/catalog/search"),
    ("GET", "/api/v1/catalog/highlights"),
    ("GET", "/api/v1/catalog/products/{product_id}/recommendations"),
    ("GET", "/api/v1/catalog/recommendations/trending"),
    ("GET", "/api/v1/catalog/recommendations/cart"),
    ("GET", "/api/v1/catalog/recommendations/me"),
    ("GET", "/api/v1/meta/countries"),
    ("GET", "/api/v1/meta/currencies"),
]

# Fields that are open on purpose. `size_guide` is the supplier's own chart, passed through. The
# other two exist only on the admin product, whose free-form storage they mirror.
OPEN_FIELDS = {"size_guide", "metafields", "attributes"}


def _untyped(schema: dict, spec: dict, where: str, seen: frozenset = frozenset()) -> list[str]:
    """Every place in `schema` that a generated client could only type as "anything"."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return []
        return _untyped(spec["components"]["schemas"][name], spec, name, seen | {name})
    for combinator in ("anyOf", "oneOf", "allOf"):
        if combinator in schema:
            return [p for s in schema[combinator] for p in _untyped(s, spec, where, seen)]
    kind = schema.get("type")
    if kind == "array":
        return _untyped(schema.get("items") or {}, spec, where + "[]", seen)
    if kind == "object":
        found: list[str] = []
        props = schema.get("properties") or {}
        for name, sub in props.items():
            if name not in OPEN_FIELDS:
                found += _untyped(sub, spec, f"{where}.{name}", seen)
        extra = schema.get("additionalProperties")
        if isinstance(extra, dict):
            found += _untyped(extra, spec, where + "{}", seen)
        elif not props:
            found.append(where)
        return found
    return [] if kind else [where]


@pytest.mark.parametrize(("method", "path"), TYPED, ids=lambda v: v)
def test_the_response_has_no_untyped_object(method, path):
    spec = app.openapi()
    operation = spec["paths"][path][method.lower()]
    response = operation["responses"].get("200") or operation["responses"]["201"]
    schema = response["content"]["application/json"]["schema"]
    assert _untyped(schema, spec, path) == []


async def test_the_storefront_builder_and_its_model_list_the_same_fields(db):
    made = await product(db, "Harbour at Dusk", variants=[variant(options={"Size": "M"})])
    db.add(ProductImage(product_id=made.id, url="https://cdn.example/a.jpg", alt="a", position=0))
    await db.flush()
    await db.refresh(made, attribute_names=["images", "variants"])
    view = printify_sync.present_public(made)

    assert set(view) == set(PublicProductResponse.model_fields)
    assert set(view["variants"][0]) == set(PublicVariant.model_fields)
    assert set(view["images"][0]) == set(PublicImage.model_fields)
    PublicProductResponse.model_validate(view)  # and the real values fit the types


async def test_an_anonymous_caller_gets_the_storefront_view_and_an_admin_the_full_product(
    client, admin_headers, db
):
    made = await product(db, "Harbour at Dusk")
    public = (await client.get(f"{P}/products/{made.id}")).json()
    assert {"currency", "available", "price_from_minor"} <= set(public)
    assert not {"metafields", "created_at", "has_artwork"} & set(public)

    admin = (await client.get(f"{P}/products/{made.id}", headers=admin_headers)).json()
    assert {"metafields", "created_at", "has_artwork"} <= set(admin)
    assert not {"currency", "price_from_minor"} & set(admin)


async def test_a_product_with_hand_made_options_still_renders(client, db):
    made = await product(db, "Manual", variants=[variant(options={"Size": "S"})])
    made.metafields = {"options": [{"name": "Size", "values": [{"title": "S"}, {"title": "M"}]}]}
    await db.flush()
    body = (await client.get(f"{P}/products/{made.id}")).json()
    assert body["options"] == [
        {"name": "Size", "type": "", "values": [{"id": None, "title": "S", "hex": None}]}
    ]


async def test_search_facets_are_typed_and_keep_their_numbers(client, db):
    await product(db, "Harbour", tags=["sea"], variants=[variant(2000, options={"Size": "M"})])
    body = (await client.get(f"{P}/search", params={"q": "harbour", "facets": "true"})).json()
    facets = body["facets"]
    assert set(facets) == {
        "total",
        "tags",
        "options",
        "categories",
        "colour_families",
        "price_minor",
        "on_sale",
        "available",
    }
    assert facets["price_minor"] == {"min": 2000, "max": 2000}
    assert facets["tags"] == [{"value": "sea", "count": 1}]
    assert facets["options"]["Size"] == [{"value": "M", "count": 1}]


async def test_the_meta_lists_have_exactly_their_documented_fields(client):
    countries = (await client.get("/api/v1/meta/countries")).json()
    assert countries and all(
        set(c)
        == {
            "code",
            "name",
            "postal_required",
            "postal_pattern",
            "postal_example",
            "province_required",
            "provinces",
        }
        for c in countries
    )
    currencies = (await client.get("/api/v1/meta/currencies")).json()
    assert [c["code"] for c in currencies] == ["USD", "EUR", "GBP", "NGN"]
    assert all(set(c) == {"code", "symbol", "exponent", "available"} for c in currencies)
