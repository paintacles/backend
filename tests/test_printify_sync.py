"""Printify sync: normalize/diff/apply against the real raw capture."""

import json
from pathlib import Path

import pytest

from domains.catalog import printify_sync

RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)


@pytest.fixture(scope="module")
def raw():
    return json.loads(RAW.read_text())


def test_hex_colors_present(raw):
    norm = printify_sync.normalize_product(raw, None)
    color_opt = next(o for o in norm["options"] if o["type"] == "color")
    assert color_opt["values"][0]["hex"] == "#ffffff"
    assert all(v["hex"] for v in color_opt["values"])
    size_opt = next(o for o in norm["options"] if o["type"] == "size")
    assert all(v["hex"] is None for v in size_opt["values"])


def test_variant_option_resolution(raw):
    norm = printify_sync.normalize_product(raw, None)
    first = norm["variants"][0]
    # Option names are canonical whatever the blank calls them ("Comfort Colors® Colors").
    assert first["options"] == {"Color": "Orchid", "Size": "3XL"}
    assert first["price_minor"] == 3630 and first["cost_minor"] == 2130


def test_description_clean_separates_size_guide(raw):
    assert 'id="size-guide"' in raw["description"]
    clean = printify_sync.description_clean(raw["description"])
    assert "size-guide" not in clean and "<" not in clean and len(clean) > 0
    assert "Product features\n- " in clean


def test_description_clean_keeps_paragraphs_and_bullets():
    clean = printify_sync.description_clean(
        "<p>Intro.</p>"
        "<p>Product features<br/>- Solid cotton<br/>- Smooth fabric</p>"
        "<p>Care instructions<br/>- Warm wash<br/>- Do not iron</p>"
    )
    assert clean == (
        "Intro.\n\n"
        "Product features\n- Solid cotton\n- Smooth fabric\n\n"
        "Care instructions\n- Warm wash\n- Do not iron"
    )


def test_description_clean_drops_inline_tags_without_splitting_words():
    assert printify_sync.html_to_text("soft<strong>ness</strong>") == "softness"


def test_description_clean_turns_html_list_items_into_bullets():
    clean = printify_sync.description_clean(
        "<ul><li>Solid cotton</li><li>- Smooth fabric</li></ul>"
    )
    assert clean == "- Solid cotton\n- Smooth fabric"


def test_recleaned_description_only_trusts_the_legacy_flattened_value(raw):
    legacy = printify_sync.legacy_description_clean(raw["description"])
    cleaned = printify_sync.description_clean(raw["description"])

    assert printify_sync.recleaned_description(legacy, raw["description"]) == cleaned
    assert printify_sync.recleaned_description(cleaned, raw["description"]) is None
    assert printify_sync.recleaned_description("Our own words", raw["description"]) is None
    assert printify_sync.recleaned_description(None, raw["description"]) is None


def test_slug_pattern(raw):
    norm = printify_sync.normalize_product(raw, None)
    slug = printify_sync.slug_for(norm["title"])
    import re

    assert re.match(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", slug)


def test_provider_ids_kept_out_of_public_view(raw):
    norm = printify_sync.normalize_product(raw, None)
    assert norm["blueprint_id"] == 706 and norm["print_provider_id"] == 99


async def test_import_then_refresh_unchanged(db, raw):
    product, report = await printify_sync.import_printify_product(db, raw, None)
    assert report["variants_imported"] == 100  # only is_enabled
    assert report["skipped_disabled"] == len(raw["variants"]) - 100
    assert len(product.images) == len(raw["images"])
    assert product.metafields["version"] == 1
    assert product.metafields["provider"]["blueprint_id"] == 706
    assert "size-guide" not in (product.description or "")

    report2 = await printify_sync.apply_content_sync(db, product, raw, None)
    assert report2["unchanged"] is True
    assert report2["variants_updated"] == 0 and report2["variants_added"] == 0


async def test_refresh_writes_only_changes(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    changed = json.loads(json.dumps(raw))
    enabled_idx = [i for i, v in enumerate(changed["variants"]) if v["is_enabled"]]
    changed["variants"][enabled_idx[0]]["price"] = 9999  # manage_price off → no price write
    v1 = changed["variants"][enabled_idx[1]]
    v1["is_available"] = not v1["is_available"]
    report = await printify_sync.apply_content_sync(db, product, changed, None)
    assert report["unchanged"] is False
    # variant[0]: provider price recorded, retail price untouched (manage_price off).
    # variant[1]: availability flag. Retail price never follows the provider.
    assert report["variants_updated"] == 2
    assert report["variants_added"] == 0
    from domains.catalog import service as catalog_service

    fresh = await catalog_service.get_by_id(db, product.id)
    by_pid = {(v.attributes or {})["provider_variant_id"]: v for v in fresh.variants}
    v0 = by_pid[str(changed["variants"][enabled_idx[0]]["id"])]
    assert v0.price_minor != 9999 and v0.attributes["provider_price_minor"] == 9999


async def test_retire_disabled_variant(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    changed = json.loads(json.dumps(raw))
    target = next(v for v in changed["variants"] if v["is_enabled"])
    target["is_enabled"] = False
    report = await printify_sync.apply_content_sync(db, product, changed, None)
    assert report["variants_retired"] == 1


async def test_availability_writes_levels_only(db, raw):
    from domains.catalog import service as catalog_service

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    before_title, before_price = product.title, product.variants[0].price_minor
    report = await printify_sync.apply_availability_sync(db, product, raw)
    assert report["levels"] == 100
    assert report["levels_written"] == 100
    fresh = await catalog_service.get_by_id(db, product.id)
    assert fresh.title == before_title and fresh.variants[0].price_minor == before_price


async def test_public_view_hides_provider(db, raw):
    from domains.catalog.models import ProductStatus

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    product.status = ProductStatus.ACTIVE
    view = printify_sync.present_public(product)
    blob = json.dumps(view)
    assert "blueprint" not in blob and "cost_minor" not in blob and "shop_id" not in blob
    assert "sync" not in blob and "safety" not in blob.lower()
    assert view["options"][0]["values"][0]["hex"] == "#ffffff"
    assert len(view["variants"]) == 100
    assert len(view["images"]) == len(product.images)


async def test_storefront_route_filters_and_gates(client, db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    r = await client.get(f"/api/v1/catalog/products/handle/{product.handle}/storefront")
    assert r.status_code == 404  # draft → hidden
    from domains.catalog.models import ProductStatus

    product.status = ProductStatus.ACTIVE
    db.add(product)
    r = await client.get(f"/api/v1/catalog/products/handle/{product.handle}/storefront")
    assert r.status_code == 200
    blob = r.text
    assert "blueprint" not in blob and "printify_product_id" not in blob


class _FakePrintifyAdapter:
    def __init__(self, raw):
        self._raw = raw

    async def get_shop_product(self, *, printify_product_id):
        assert printify_product_id == self._raw["id"]
        return self._raw


async def test_availability_sweep_updates_flags_and_levels(db, monkeypatch, raw):
    from domains.fulfillment.adapters import registry
    from workers.tasks.sync import run_printify_availability_sweep

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    changed = json.loads(json.dumps(raw))
    enabled = [v for v in changed["variants"] if v["is_enabled"]]
    enabled[0]["is_enabled"] = False
    enabled[1]["is_available"] = not enabled[1]["is_available"]
    monkeypatch.setattr(registry, "get", lambda name: _FakePrintifyAdapter(changed))

    report = await run_printify_availability_sweep(db)
    # The disabled variant's SKU is written too (as 0): a stale level would keep
    # telling provider selection that stock exists.
    assert report == {
        "swept": 1,
        "flags_changed": 2,
        "levels_written": 100,
        "failed": 0,
        "warnings": [],
    }

    from domains.catalog import service as catalog_service
    from domains.inventory import service as inventory_service

    fresh = await catalog_service.get_by_id(db, product.id)
    by_pid = {(v.attributes or {})["provider_variant_id"]: v for v in fresh.variants}
    assert by_pid[str(enabled[0]["id"])].attributes["provider_enabled"] is False
    gone_total, _ = await inventory_service.availability(db, by_pid[str(enabled[0]["id"])].sku)
    assert gone_total == 0
    total, _ = await inventory_service.availability(db, by_pid[str(enabled[1]["id"])].sku)
    assert total == (0 if not enabled[1]["is_available"] else 999)


async def test_availability_sweep_empty_is_credential_free(db):
    from workers.tasks.sync import run_printify_availability_sweep

    assert await run_printify_availability_sweep(db) == {
        "swept": 0,
        "flags_changed": 0,
        "levels_written": 0,
        "failed": 0,
        "warnings": [],
    }


async def test_pull_sweep_routes(client, db, monkeypatch, raw):
    import os

    monkeypatch.setenv("TASK_PULL_SECRET", "s3cr3t")
    bad = {"X-Task-Secret": "nope"}
    good = {"X-Task-Secret": "s3cr3t"}
    assert (await client.post("/internal/tasks/pull", headers=bad)).status_code == 401
    r = await client.post("/internal/sync/reconcile-fulfillments", headers=bad)
    assert r.status_code == 401
    r = await client.post("/internal/sync/printify-availability", headers=bad)
    assert r.status_code == 401

    r = await client.post("/internal/sync/reconcile-fulfillments", headers=good)
    assert r.status_code == 200 and r.json()["swept"] == 0
    r = await client.post("/internal/sync/printify-availability", headers=good)
    assert r.status_code == 200 and r.json()["swept"] == 0

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    from domains.fulfillment.adapters import registry

    monkeypatch.setattr(registry, "get", lambda name: _FakePrintifyAdapter(raw))
    r = await client.post("/internal/sync/printify-availability", headers=good)
    assert r.status_code == 200 and r.json()["swept"] == 1
    assert r.json()["failed"] == 0
    _ = os, product


def _publish_body(topic, pid="69cc23178b0a6595e1041a36"):
    return {
        "id": f"evt-{topic}",
        "type": topic,
        "created_at": "2022-05-17 15:00:00+00:00",
        "resource": {"id": pid, "type": "product", "data": {"shop_id": 26681050}},
    }


async def test_publish_succeeded_enqueues_refresh(db, monkeypatch, raw):
    from sqlalchemy import func, select

    from domains.fulfillment.adapters import registry
    from domains.fulfillment.adapters.printify import PrintifyAdapter
    from domains.ops.models import TaskOutbox
    from domains.webhooks import service as webhooks_service

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    recorded: list[tuple[str, str]] = []

    class _HandshakeAdapter:
        """Real webhook parsing (the reader uses no client state); confirmations
        recorded instead of sent. Serves the product payload the refresh reads."""

        def parse_webhook(self, body: dict):
            return PrintifyAdapter.__new__(PrintifyAdapter).parse_webhook(body)

        async def get_shop_product(self, *, printify_product_id: str) -> dict:
            return raw

        async def get_size_guide(self, *, blueprint_id: int) -> dict | None:
            return None

        async def confirm_publish_succeeded(self, *, printify_product_id, external):
            pass

        async def confirm_publish_failed(self, *, printify_product_id, reason):
            recorded.append((printify_product_id, reason))

    monkeypatch.setattr(registry, "get", lambda name: _HandshakeAdapter())

    applied, note = await webhooks_service.ingest(
        db, "printify", _publish_body("product:publish:succeeded"), actor="test"
    )
    assert (applied, note) == (True, "applied")
    rows = (await db.execute(select(TaskOutbox))).scalars().all()
    rows = [r for r in rows if r.task_name == "sync.printify_refresh"]
    assert len(rows) == 1
    assert rows[0].payload == {"product_id": str(product.id)}

    applied, _ = await webhooks_service.ingest(
        db, "printify", _publish_body("product:publish:started"), actor="test"
    )
    assert applied is True
    # started answers at once and queues the handshake; nothing is reported yet
    assert recorded == []
    queued = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.task_name == "sync.printify_publish")
            )
        )
        .scalars()
        .all()
    )
    assert [row.payload for row in queued] == [{"printify_product_id": raw["id"]}]

    # The task closes it: the product is found, the content refresh wires nothing (no
    # artwork was ever stored, so the maps stay empty) and the readiness gate refuses,
    # so the publish is reported as failed instead of hanging.
    from workers.tasks.sync import run_printify_publish

    await run_printify_publish(db, **queued[0].payload)
    assert len(recorded) == 1
    pid, reason = recorded[0]
    assert pid == raw["id"]
    assert reason.startswith("not sellable: ")
    n = await db.scalar(
        select(func.count())
        .select_from(TaskOutbox)
        .where(TaskOutbox.task_name == "sync.printify_refresh")
    )
    assert n == 1  # the handshake itself queues no refresh


async def test_runner_executes_queued_refresh(db, monkeypatch, raw):
    from domains.fulfillment.adapters import registry
    from workers.runner import _run_printify_refresh

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    changed = json.loads(json.dumps(raw))
    changed["variants"][0]["title"] = "New Title Here"
    monkeypatch.setattr(registry, "get", lambda name: _FakePrintifyAdapter(changed))
    await _run_printify_refresh(db, {"product_id": str(product.id)})

    from domains.catalog import service as catalog_service

    fresh = await catalog_service.get_by_id(db, product.id)
    titles = {(v.attributes or {})["provider_variant_id"]: v.title for v in fresh.variants}
    assert "New Title Here" in titles.values()


async def test_price_drift_review_queue(db, raw):
    from domains.admin import service as admin_service
    from domains.catalog import repository as catalog_repo

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    variant = product.variants[0]
    variant.price_minor += 100
    await catalog_repo.save(db, product)

    items = await admin_service.review_queue(db)
    drift = [i for i in items if i.kind == "price_drift"]
    assert len(drift) == 1 and drift[0].product_id == product.id
    assert "variant(s) priced off provider" in drift[0].detail


async def test_mirror_backfills_existing_rows_once(db, monkeypatch, raw):
    from domains.catalog import printify_sync as sync_mod

    calls: list[str] = []
    mirrored = "https://cdn.test/printify/mirrored.jpg"
    monkeypatch.setenv("R2_PUBLIC_BASE", "https://cdn.test")

    async def fake_mirror(url: str) -> str:
        calls.append(url)
        return mirrored

    monkeypatch.setattr(sync_mod, "_mirror_image", fake_mirror)
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    assert len(calls) == 0  # mirror off by default

    report = await printify_sync.apply_content_sync(db, product, raw, None, mirror_images=True)
    assert report["unchanged"] is False  # unmirrored rows bypass the unchanged shortcut
    assert len(calls) == len(product.images)
    assert all(i.url == mirrored for i in product.images)
    assert len(product.metafields["images_meta"]["mirrored_ids"]) == len(product.images)

    calls.clear()
    report2 = await printify_sync.apply_content_sync(db, product, raw, None, mirror_images=True)
    assert report2["unchanged"] is True  # stable now: no refetch, no rewrite
    assert calls == []


async def test_imported_products_get_a_clean_slug_and_a_uid(db, raw):
    first, _ = await printify_sync.import_printify_product(db, raw, None)
    assert first.slug == printify_sync.slug_for(first.title)
    assert first.handle == f"{first.slug}-{first.uid}" and len(first.uid) == 8


async def test_refresh_drops_a_mockup_the_provider_removed(db, raw):
    """Republishing after a mockup was removed in Printify deletes its image row. The
    deleted row must also leave `product.images`, or saving the product cascades onto
    it and the whole sync fails ("Instance ... has been deleted")."""
    from domains.catalog import service as catalog_service

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    dropped = printify_sync._pick_sync_images(printify_sync.normalize_product(raw, None)["images"])[
        0
    ]["mockup_id"]
    changed = json.loads(json.dumps(raw))
    changed["images"] = [i for i in changed["images"] if str(i.get("mockup_id")) != dropped]

    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    report = await printify_sync.apply_content_sync(db, fresh, changed, None)

    assert report["unchanged"] is False
    assert dropped not in {i.provider_mockup_id for i in fresh.images}
    reloaded = await catalog_service.get_by_id(db, product.id)
    assert dropped not in {i.provider_mockup_id for i in reloaded.images}
    wanted = printify_sync._pick_sync_images(
        printify_sync.normalize_product(changed, None)["images"]
    )
    assert {i.provider_mockup_id for i in reloaded.images} == {img["mockup_id"] for img in wanted}
    assert all("Paintacles" in (i.alt or "") for i in reloaded.images)


async def test_every_mockup_is_imported_with_the_variants_it_is_for(db, raw):
    """No image cap: a product with many colours keeps every colour's pictures, and each row
    remembers the supplier variants it applies to."""
    product, _ = await printify_sync.import_printify_product(db, raw, None)

    assert len(product.images) == len(raw["images"])
    by_mockup = {str(i["mockup_id"]): [str(v) for v in i["variant_ids"]] for i in raw["images"]}
    for image in product.images:
        assert image.provider_variant_ids == by_mockup[image.provider_mockup_id]
        assert "Paintacles" in (image.alt or "")


async def test_refresh_backfills_the_variants_of_images_synced_before_they_were_stored(db, raw):
    """Products imported before images stored their variants carry empty lists. The next
    refresh must rewrite them rather than call the product unchanged."""
    from domains.catalog import service as catalog_service

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    expected = {i.alt: list(i.provider_variant_ids) for i in product.images}
    for image in product.images:
        image.provider_variant_ids = []
    meta = dict(product.metafields)
    meta["sync"] = {**meta["sync"], "last_content_hash": "from-before-image-links"}
    product.metafields = meta
    await db.flush()

    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    report = await printify_sync.apply_content_sync(db, fresh, raw, None)

    assert report["unchanged"] is False
    assert {i.alt: list(i.provider_variant_ids) for i in fresh.images} == expected
    again = await printify_sync.apply_content_sync(db, fresh, raw, None)
    assert again["unchanged"] is True


async def test_public_images_carry_the_listed_variants_they_are_for(db, raw):
    """A colour's mockup lists that colour's variants; a picture with no supplier link is
    shared (empty); one made only for unlisted variants is left out."""
    from domains.catalog.models import ProductImage

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    listed = {str(v.id) for v in product.variants if v.attributes.get("listed", True)}
    shared = ProductImage(product_id=product.id, url="https://cdn.example/s.jpg", alt="shared")
    orphan = ProductImage(
        product_id=product.id,
        url="https://cdn.example/o.jpg",
        alt="orphan",
        provider_variant_ids=["999999999"],
    )
    db.add_all([shared, orphan])
    await db.flush()
    await db.refresh(product, attribute_names=["images", "variants"])

    images = {i["alt"]: i for i in printify_sync.present_public(product)["images"]}

    assert images["shared"]["variant_ids"] == []
    assert "orphan" not in images
    linked = [i for alt, i in images.items() if alt not in {"shared"}]
    assert linked and all(i["variant_ids"] for i in linked)
    assert all(set(i["variant_ids"]) <= listed for i in linked)


async def test_refresh_all_queues_one_refresh_per_linked_product_once(
    client, admin_headers, db, raw
):
    from sqlalchemy import select

    from domains.ops.models import TaskOutbox
    from tests.test_storefront_schemas import product as manual_product

    linked, _ = await printify_sync.import_printify_product(db, raw, None)
    await manual_product(db, "Hand made, not from the partner")
    await db.flush()
    url = "/api/v1/admin/sync/printify/refresh-all"
    why = {"reason": "backfill the pictures of each colour", "confirmed": True}

    first = await client.post(url, json=why, headers=admin_headers)
    again = await client.post(url, json=why, headers=admin_headers)

    assert first.status_code == 200, first.text[:300]
    assert first.json() == {"queued": 1, "already_queued": 0, "not_linked": 1}
    assert again.json() == {"queued": 0, "already_queued": 1, "not_linked": 1}
    rows = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.task_name == "sync.printify_refresh")
            )
        )
        .scalars()
        .all()
    )
    assert [r.payload for r in rows] == [{"product_id": str(linked.id)}]


async def test_refresh_all_needs_the_second_intent(client, admin_headers):
    r = await client.post(
        "/api/v1/admin/sync/printify/refresh-all",
        json={"reason": "backfill the pictures of each colour", "confirmed": False},
        headers=admin_headers,
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "unconfirmed"


async def test_refresh_all_is_for_admins_only(client):
    r = await client.post(
        "/api/v1/admin/sync/printify/refresh-all",
        json={"reason": "backfill the pictures of each colour", "confirmed": True},
    )
    assert r.status_code in (401, 403)


async def test_public_view_flags_the_suppliers_primary_variant(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)

    flagged = [v for v in printify_sync.present_public(product)["variants"] if v["is_default"]]

    assert len(flagged) == 1
    assert flagged[0]["position"] == 0  # imported first, so the storefront order agrees


async def test_refresh_moves_the_primary_variant(db, raw):
    """The owner picks another primary variant at the supplier: the next refresh must move the
    flag, or the storefront keeps opening the product on the old one."""
    from domains.catalog import service as catalog_service

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    changed = json.loads(json.dumps(raw))
    enabled = [v for v in changed["variants"] if v["is_enabled"]]
    old = next(v for v in enabled if v.get("is_default"))
    new = next(v for v in enabled if not v.get("is_default"))
    old["is_default"], new["is_default"] = False, True

    report = await printify_sync.apply_content_sync(db, product, changed, None)

    assert report["unchanged"] is False
    fresh = await catalog_service.get_by_id(db, product.id)
    flagged = [v for v in printify_sync.present_public(fresh)["variants"] if v["is_default"]]
    assert len(flagged) == 1
    assert flagged[0]["sku"] == new["sku"]


async def test_public_images_expose_seo_alt_text_and_no_raw_mockup_ids(db, raw):
    """The public API must provide SEO-friendly alt text and never leak internal mockup IDs."""
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    public = printify_sync.present_public(product)

    assert len(public["images"]) > 0
    for img in public["images"]:
        assert img["alt"] is not None
        assert "Paintacles" in img["alt"]
        assert product.title in img["alt"]
        # Must not be a raw supplier mockup ID
        mockup_ids = {i["mockup_id"] for i in raw["images"]}
        assert img["alt"] not in mockup_ids


async def test_custom_alt_text_is_preserved_during_sync_reconciliation(db, raw):
    """Admin or SEO edits to alt text must not cause sync to treat the mockup as dropped."""
    from domains.catalog import service as catalog_service

    product, _ = await printify_sync.import_printify_product(db, raw, None)
    first_image = product.images[0]
    original_mockup_id = first_image.provider_mockup_id
    custom_alt = "Handcrafted Artisan Seasonal Mug - Custom Alt Text"
    first_image.alt = custom_alt
    await db.flush()

    fresh = await catalog_service.get_by_id(db, product.id, for_update=True)
    await printify_sync.apply_content_sync(db, fresh, raw, None)

    reloaded = await catalog_service.get_by_id(db, product.id)
    kept_image = next(i for i in reloaded.images if i.provider_mockup_id == original_mockup_id)
    assert kept_image.alt == custom_alt


async def test_public_images_sanitizes_legacy_images_without_provider_mockup_id(db, raw):
    """Storefront must derive view-specific SEO alt text and never leak supplier mockup ids,
    even for legacy rows where provider_mockup_id is NULL and alt contains a raw mockup id."""
    product, _ = await printify_sync.import_printify_product(db, raw, None)

    # Revert image rows to pre-13cecbf legacy state (provider_mockup_id is None, alt has raw mockup id)
    for img_row, raw_img in zip(product.images, printify_sync._pick_sync_images(raw["images"])):
        img_row.provider_mockup_id = None
        img_row.alt = raw_img["mockup_id"]
    await db.flush()

    public = printify_sync.present_public(product)
    mockup_ids = {i["mockup_id"] for i in raw["images"]}

    assert len(public["images"]) > 0
    for img in public["images"]:
        assert img["alt"] is not None
        assert "Paintacles" in img["alt"]
        assert product.title in img["alt"]
        assert img["alt"] not in mockup_ids

    # The first image (position 0) or front/back should have descriptive view text
    assert any("View" in img["alt"] or "Main" in img["alt"] for img in public["images"])


async def test_backfill_product_image_alts_script(db, raw, monkeypatch):
    """The backfill script updates legacy provider_mockup_id and alt while preserving custom copy."""
    import argparse

    from scripts import backfill_product_image_alts

    product, _ = await printify_sync.import_printify_product(db, raw, None)

    # Set up legacy state
    for idx, (img_row, raw_img) in enumerate(
        zip(product.images, printify_sync._pick_sync_images(raw["images"]))
    ):
        if idx == 0:
            # Custom admin curated alt text
            img_row.alt = "Custom Summer Shirt Art"
            img_row.provider_mockup_id = None
        else:
            img_row.alt = raw_img["mockup_id"]
            img_row.provider_mockup_id = None
    await db.flush()

    # Run the backfill script for this product with --apply
    args = argparse.Namespace(apply=True, product_id=product.id, verbose=False)
    report = await backfill_product_image_alts.run(args, session=db)
    assert report["products_modified"] == 1
    assert report["alts_updated"] > 0

    from domains.catalog import service as catalog_service

    reloaded = await catalog_service.get_by_id(db, product.id)

    # Custom alt text must be preserved, but provider_mockup_id backfilled
    custom_img = reloaded.images[0]
    assert custom_img.alt == "Custom Summer Shirt Art"
    assert custom_img.provider_mockup_id is not None

    # Other images must have provider_mockup_id and SEO alt text backfilled
    mockup_ids = {i["mockup_id"] for i in raw["images"]}
    for img in reloaded.images[1:]:
        assert img.provider_mockup_id is not None
        assert img.alt not in mockup_ids
        assert "Paintacles" in (img.alt or "")
        assert product.title in (img.alt or "")
