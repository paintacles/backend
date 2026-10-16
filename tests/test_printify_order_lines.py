"""Printify order lines are built in the shapes Printify documents, from refs frozen at
checkout; a line we cannot express exactly is refused before any request is sent."""

import json
from pathlib import Path

import pytest

from domains.catalog import printify_sync
from domains.fulfillment import repository as fulfillment_repo
from domains.fulfillment.adapters.printify import PrintifyAdapter
from shared.providers import FulfillmentLine, ProviderLineUnmapped

RAW = (
    Path(__file__).parent.parent / ".printify_raw" / "product.69cc23178b0a6595e1041a36.v1.raw.json"
)
REFS = {
    "product_id": "5bfd0b66a342bcc9b5563216",
    "blueprint_id": 9,
    "print_provider_id": 5,
    "print_positions": ["front", "back"],
}


def _line(files=(), refs=None, variant="17887", qty=2) -> FulfillmentLine:
    return FulfillmentLine(
        sku="SKU-1",
        quantity=qty,
        provider_variant_id=variant,
        files=list(files),
        provider_refs=REFS if refs is None else refs,
    )


def test_files_build_the_new_product_shape_with_positions_in_order():
    items = PrintifyAdapter.build_line_items([_line(["https://a/1.png", "https://a/2.png"])])
    assert items == [
        {
            "print_provider_id": 5,
            "blueprint_id": 9,
            "variant_id": 17887,
            "quantity": 2,
            "print_areas": {"front": "https://a/1.png", "back": "https://a/2.png"},
        }
    ]
    assert "print_files" not in items[0]


def test_no_files_builds_the_existing_product_shape():
    items = PrintifyAdapter.build_line_items([_line()])
    assert items == [{"product_id": "5bfd0b66a342bcc9b5563216", "variant_id": 17887, "quantity": 2}]


@pytest.mark.parametrize(
    ("files", "refs"),
    [
        (["https://a/1.png"], {}),
        (["https://a/1.png"], {"blueprint_id": 9, "print_positions": ["front"]}),
        (["https://a/1.png"], {"print_provider_id": 5, "blueprint_id": 9}),
        (["https://a/1.png", "https://a/2.png", "https://a/3.png"], REFS),
        ([], {"blueprint_id": 9}),
        (
            ["https://a/1.png"],
            {"print_provider_id": "5", "blueprint_id": 9, "print_positions": ["front"]},
        ),
    ],
)
def test_lines_we_cannot_express_are_refused(files, refs):
    with pytest.raises(ProviderLineUnmapped):
        PrintifyAdapter.build_line_items([_line(files, refs)])


def test_non_numeric_provider_variant_is_refused():
    with pytest.raises(ProviderLineUnmapped):
        PrintifyAdapter.build_line_items([_line(["https://a/1.png"], variant="abc")])


def test_one_bad_line_refuses_the_whole_order():
    with pytest.raises(ProviderLineUnmapped):
        PrintifyAdapter.build_line_items(
            [_line(["https://a/1.png"]), _line(["https://a/1.png"], {})]
        )


@pytest.fixture(scope="module")
def raw():
    return json.loads(RAW.read_text())


def test_positions_come_from_the_variants_own_print_area(raw):
    norm = printify_sync.normalize_product(raw, None)
    area = raw["print_areas"][0]
    expected = []
    for placeholder in area["placeholders"]:
        if placeholder["position"] not in expected:
            expected.append(placeholder["position"])
    vid = str(area["variant_ids"][0])
    assert norm["print_positions"][vid] == expected
    assert printify_sync._variant_refs(norm, vid) == {
        "product_id": raw["id"],
        "blueprint_id": raw["blueprint_id"],
        "print_provider_id": raw["print_provider_id"],
        "print_positions": expected,
    }


def test_positions_change_the_content_hash(raw):
    norm = printify_sync.normalize_product(raw, None)
    other = json.loads(json.dumps(raw))
    other["print_areas"][0]["placeholders"][0]["position"] = "sleeve"
    changed = printify_sync.normalize_product(other, None)
    assert printify_sync.content_hash(
        printify_sync._hashable_norm(norm)
    ) != printify_sync.content_hash(printify_sync._hashable_norm(changed))


async def test_import_records_refs_and_refresh_keeps_artwork_owned_files(db, raw):
    product, _ = await printify_sync.import_printify_product(db, raw, None)
    variant = product.variants[0]
    pid = variant.attributes["provider_variant_id"]
    row = await fulfillment_repo.get_map(db, variant.id, "printify")
    assert row is not None
    assert row.provider_refs["product_id"] == raw["id"]
    assert row.provider_refs["print_positions"]

    await fulfillment_repo.upsert_map(
        db, variant.id, "printify", pid, {"urls": ["https://files.example/a.png"]}
    )
    row = await fulfillment_repo.get_map(db, variant.id, "printify")
    assert row.provider_refs["product_id"] == raw["id"]  # admin edit kept the refs

    row.provider_refs = {}
    await fulfillment_repo.save(db, row)
    norm = printify_sync.normalize_product(raw, None)
    await printify_sync._ensure_maps(db, product, norm)
    row = await fulfillment_repo.get_map(db, variant.id, "printify")
    assert row.provider_refs["product_id"] == raw["id"]  # refresh repaired the refs
    assert row.print_files == {"urls": ["https://files.example/a.png"]}  # and kept the files
