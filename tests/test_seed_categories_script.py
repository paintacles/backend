"""scripts/seed_categories.py brings the live category list to the agreed set, safely and once."""

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import select

from domains.catalog import category_repository as repo
from domains.catalog import category_service
from domains.catalog.models import Category, Product
from tests.category_support import blueprint, make_category, place
from tests.search_support import product

SCRIPT = Path(__file__).parent.parent / "scripts" / "seed_categories.py"


class _Session:
    """Stands in for async_session_factory(): the test's own session, with commit and rollback
    only recorded (the harness owns the outer transaction)."""

    def __init__(self, db):
        self._db = db
        self.committed = False
        self.rolled_back = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back = True

    def __getattr__(self, name):
        return getattr(self._db, name)


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("seed_categories", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def session(script, db, monkeypatch):
    made = _Session(db)
    monkeypatch.setattr(script, "async_session_factory", lambda: made)
    monkeypatch.setattr(script, "_where", lambda _db: "test/db")
    return made


async def _live_state(db) -> dict[str, Category]:
    """The categories as they stand in the live database, rank by rank."""
    rows = [
        ("hoodies", "Hoodies", ["hood", "hooded", "hoodie"], "Size"),
        ("sweatshirts", "Sweatshirts", ["sweatshirt", "crewneck"], "Size"),
        ("t-shirts", "T-Shirts", ["tshirt", "tee"], "Size"),
        ("mugs", "Mugs", ["mug", "tumbler"], "Capacity"),
        ("blankets", "Blankets", ["blanket"], "Size"),
        ("wall-art", "Wall Art", ["poster", "print", "framed"], "Size"),
        ("ornaments", "Ornaments", ["ornament"], "Size"),
        ("home-decor", "Home Decor", ["decor"], "Size"),
    ]
    made = {}
    for position, (slug, name, words, label) in enumerate(rows):
        made[slug] = await make_category(
            db, name, words, slug=slug, position=position, size_label=label
        )
    return made


async def _stock(db, title: str, blueprint_title: str, *tags: str) -> Product:
    made = await product(db, title)
    made.metafields = blueprint(blueprint_title, tags=list(tags))
    await db.flush()
    await category_service.assign_auto(db, made)
    return made


async def _by_name(db) -> dict[str, Category]:
    return {c.name: c for c in await repo.list_categories(db)}


async def _category_of(db, made: Product) -> str:
    await db.refresh(made)
    return (await db.get(Category, made.category_id)).name


async def test_dry_run_changes_are_rolled_back_not_saved(script, session, db):
    await _live_state(db)
    await script.run(apply=False, say=lambda _line: None)
    assert session.rolled_back and not session.committed


async def test_apply_commits(script, session, db):
    await _live_state(db)
    await script.run(apply=True, say=lambda _line: None)
    assert session.committed and not session.rolled_back


async def test_apply_makes_the_agreed_list_in_order_with_others_last(script, session, db):
    await _live_state(db)
    await script.run(apply=True, say=lambda _line: None)
    listed = await repo.list_categories(db)
    assert [c.name for c in listed[:-1]] == [s.name for s in script.SPEC]
    assert listed[-1].is_fallback and listed[-1].name == "Others"
    assert [c.position for c in listed[:-1]] == list(range(len(script.SPEC)))


async def test_hoodies_merge_into_sweatshirts_keeping_its_uid_and_products(script, session, db):
    live = await _live_state(db)
    uid = live["sweatshirts"].uid
    hoodie = await _stock(db, "Cozy Hoodie", "Unisex Heavy Blend Hooded Sweatshirt")
    sweater = await _stock(db, "Crew", "Unisex Crewneck Sweatshirt")
    assert await _category_of(db, hoodie) == "Hoodies"
    await script.run(apply=True, say=lambda _line: None)
    merged = (await _by_name(db))["Sweatshirts & Hoodies"]
    assert merged.uid == uid and merged.slug == "sweatshirts-hoodies"
    assert "Hoodies" not in await _by_name(db)
    assert await _category_of(db, hoodie) == "Sweatshirts & Hoodies"
    assert await _category_of(db, sweater) == "Sweatshirts & Hoodies"


async def test_the_new_order_sends_products_where_the_owner_meant(script, session, db):
    await _live_state(db)
    long_sleeve = await _stock(db, "A", "Unisex Long Sleeve Tee", "Long-sleeve")
    tank = await _stock(db, "B", "Unisex Jersey Tank")
    baby = await _stock(db, "C", "Baby Jersey Tee", "Infant")
    tote = await _stock(db, "D", "Canvas Tote Bag", "Canvas")
    ornament = await _stock(db, "E", "Glass Ornament", "All-over print")
    mug = await _stock(db, "F", "Ceramic Mug 11oz")
    tee = await _stock(db, "G", "Heavy Cotton Tee", "Crew neck")
    await script.run(apply=True, say=lambda _line: None)
    assert await _category_of(db, long_sleeve) == "Long Sleeves"
    assert await _category_of(db, tank) == "Tank Tops"
    assert await _category_of(db, baby) == "Baby Clothing"
    assert await _category_of(db, tote) == "Bags"
    assert await _category_of(db, ornament) == "Ornaments"
    assert await _category_of(db, mug) == "Mugs"
    assert await _category_of(db, tee) == "T-Shirts"


async def test_print_is_no_longer_a_wall_art_word(script, session, db):
    await _live_state(db)
    await script.run(apply=True, say=lambda _line: None)
    assert (await _by_name(db))["Wall Art"].words == ["poster", "framed", "canvas"]


async def test_new_categories_are_visible_and_phone_cases_use_model(script, session, db):
    await _live_state(db)
    await script.run(apply=True, say=lambda _line: None)
    by_name = await _by_name(db)
    assert all(by_name[s.name].visible for s in script.SPEC)
    assert by_name["Phone Cases"].size_label == "Model" and by_name["Mugs"].size_label == "Capacity"


async def test_a_second_run_changes_nothing(script, session, db):
    await _live_state(db)
    await script.run(apply=True, say=lambda _line: None)
    ids = {
        name: (c.id, c.uid, c.position, list(c.words), list(c.exclude_words))
        for name, c in (await _by_name(db)).items()
    }
    lines: list[str] = []
    await script.run(apply=True, say=lines.append)
    actions = [ln for ln in lines if ln.startswith("  ")]
    assert actions and all(ln.startswith(("  =", "  - retire")) for ln in actions), actions
    again = {
        name: (c.id, c.uid, c.position, list(c.words), list(c.exclude_words))
        for name, c in (await _by_name(db)).items()
    }
    assert again == ids


async def test_hand_placed_products_stay_and_unknown_categories_are_kept_last(script, session, db):
    live = await _live_state(db)
    custom = await make_category(db, "Gift Sets", ["giftset"], slug="gift-sets")
    pinned = await _stock(db, "Pinned", "Ceramic Mug 11oz")
    await place(db, pinned, live["ornaments"], source="manual")
    lines: list[str] = []
    await script.run(apply=True, say=lines.append)
    assert await _category_of(db, pinned) == "Ornaments"  # the owner's choice stands
    listed = await repo.list_categories(db)
    assert [c.name for c in listed][-2:] == ["Gift Sets", "Others"]
    assert any("Gift Sets" in ln and ln.startswith("  !") for ln in lines)
    assert (await db.get(Category, custom.id)) is not None


async def test_a_fresh_database_gets_everything(script, session, db):
    await category_service.ensure_fallback(db)
    await script.run(apply=True, say=lambda _line: None)
    listed = await repo.list_categories(db)
    assert [c.name for c in listed[:-1]] == [s.name for s in script.SPEC]
    assert not (await db.scalars(select(Category).where(Category.slug == "hoodies"))).first()


def test_every_word_in_the_spec_is_a_usable_word(script):
    for spec in script.SPEC:
        assert category_service.normalize_words(spec.words) == list(spec.words), spec.name
        assert len(spec.words) <= 60
        excluded = category_service.normalize_words(spec.exclude, "exclude_words")
        assert excluded == list(spec.exclude), spec.name
        category_service.check_no_overlap(spec.words, spec.exclude)  # raises on a clash
    slugs = [s.slug for s in script.SPEC]
    assert len(slugs) == len(set(slugs))


async def test_the_agreed_exclusions_are_set(script, session, db):
    await _live_state(db)
    await script.run(apply=True, say=lambda _line: None)
    by_name = await _by_name(db)
    assert by_name["Wall Art"].exclude_words == ["tote", "bag"]
    assert by_name["Long Sleeves"].exclude_words == ["short", "laptop"]
    assert by_name["Hats"].exclude_words == ["sleeve"]
    assert by_name["Mugs"].exclude_words == []  # the rest take none


async def test_explain_shows_the_exclusions_at_work(script, session, db):
    await _live_state(db)
    await script.run(apply=True, say=lambda _line: None)
    tote = await category_service.explain(db, "Canvas Tote Bag", ["Canvas"])
    assert tote["category"].name == "Bags"
    assert [(e["category"].name, e["excluded_by"]) for e in tote["excluded"]] == [
        ("Wall Art", ["tote", "bag"])
    ]
    cap = await category_service.explain(db, "Cap Sleeve Top", [])
    assert ("Hats", ["sleeve"]) in [(e["category"].name, e["excluded_by"]) for e in cap["excluded"]]


async def test_long_sleeves_take_sleeves_but_not_short_ones_or_laptop_sleeves(script, session, db):
    await _live_state(db)
    long_sleeve = await _stock(db, "A", "Unisex Heavy Cotton Long Sleeve Tee")
    short_sleeve = await _stock(db, "B", "Unisex Short Sleeve Tee")
    laptop = await _stock(db, "C", "Laptop Sleeve")
    await script.run(apply=True, say=lambda _line: None)
    assert await _category_of(db, long_sleeve) == "Long Sleeves"
    assert await _category_of(db, short_sleeve) == "T-Shirts"
    assert await _category_of(db, laptop) == "Others"


async def test_a_changed_exclusion_is_brought_back_on_the_next_run(script, session, db):
    await _live_state(db)
    await script.run(apply=True, say=lambda _line: None)
    wall = (await _by_name(db))["Wall Art"]
    wall.exclude_words = []
    await db.flush()
    lines: list[str] = []
    await script.run(apply=True, say=lines.append)
    assert "  ~ update   Wall Art  (exclude_words)" in lines
    assert wall.exclude_words == ["tote", "bag"]
