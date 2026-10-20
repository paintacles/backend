"""The races reviews must win on a real database (SQLite ignores row locks and has no generated
columns): the customer's single edit from two devices, two moderators acting on one review, and
the rating the database computes from the five counters.

Runs only against Postgres (PAINT_TEST_DB_URL=postgresql+asyncpg://...). These tests commit for
real from separate sessions and remove their own rows.
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from domains.catalog.models import Product, ProductStatus, Variant
from domains.customers.models import Customer
from domains.orders.models import Order, OrderItem, OrderStatus
from domains.reviews import service
from domains.reviews.errors import (
    InvalidReviewTransitionError,
    ReviewEditUsedError,
)
from domains.reviews.models import Review, ReviewEvent, ReviewSource, ReviewStatus
from domains.reviews.schemas import ReviewEdit

URL = os.environ.get("PAINT_TEST_DB_URL", "")

pytestmark = pytest.mark.skipif(
    not URL.startswith("postgresql"), reason="needs Postgres (row locks, generated columns)"
)


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(URL)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    made: dict[str, list] = {"customers": [], "products": [], "orders": []}

    async def seed(status: ReviewStatus = ReviewStatus.PENDING, rating: int = 4):
        tag = uuid.uuid4().hex[:10]
        now = datetime.now(UTC)
        async with factory() as s:
            product = Product(slug=f"r-{tag}", title="Tee", status=ProductStatus.ACTIVE)
            person = Customer(email=f"r-{tag}@example.com", password_hash="x", phone="+14155550100")
            s.add_all([product, person])
            await s.flush()
            variant = Variant(product_id=product.id, sku=f"R-{tag}", title="M", price_minor=2500)
            order = Order(
                order_number=f"P-{tag.upper()}",
                customer_id=person.id,
                status=OrderStatus.FULFILLED,
                idempotency_key=tag,
                total_minor=2500,
                total_usd_minor=2500,
                currency="USD",
                provider="test",
                shipping_address={"country": "US"},
                price_breakdown={},
                items=[],
            )
            s.add_all([variant, order])
            await s.flush()
            item = OrderItem(
                order_id=order.id,
                variant_id=variant.id,
                sku=f"R-{tag}",
                title="Tee",
                quantity=1,
                unit_minor=2500,
            )
            s.add(item)
            await s.flush()
            review = Review(
                customer_id=person.id,
                product_id=product.id,
                order_id=order.id,
                order_item_id=item.id,
                rating=rating,
                body="Printed beautifully and arrived well packed.",
                status=status,
                source=ReviewSource.CUSTOMER,
                author_name="Ada L.",
                submitted_at=now,
                edit_until=now + timedelta(days=14),
                edit_count=0,
            )
            s.add(review)
            await s.commit()
            made["customers"].append(person.id)
            made["products"].append(product.id)
            made["orders"].append(order.id)
            return person.id, product.id, review.id

    yield factory, seed
    async with factory() as s:
        ids = made["customers"]
        reviews = select(Review.id).where(Review.customer_id.in_(ids))
        await s.execute(delete(ReviewEvent).where(ReviewEvent.review_id.in_(reviews)))
        await s.execute(delete(Review).where(Review.customer_id.in_(ids)))
        await s.execute(delete(OrderItem).where(OrderItem.order_id.in_(made["orders"])))
        await s.execute(delete(Order).where(Order.id.in_(made["orders"])))
        await s.execute(delete(Variant).where(Variant.product_id.in_(made["products"])))
        await s.execute(delete(Product).where(Product.id.in_(made["products"])))
        await s.execute(delete(Customer).where(Customer.id.in_(ids)))
        await s.commit()
    await engine.dispose()


async def tally(factory, product_id) -> tuple[float | None, int, list[int]]:
    async with factory() as s:
        row = (
            await s.execute(
                select(
                    Product.rating_avg,
                    Product.rating_count,
                    Product.rating_1_count,
                    Product.rating_2_count,
                    Product.rating_3_count,
                    Product.rating_4_count,
                    Product.rating_5_count,
                ).where(Product.id == product_id)
            )
        ).one()
    avg = None if row[0] is None else float(row[0])
    return avg, row[1], list(row[2:])


async def test_three_devices_editing_at_once_spend_the_one_edit_once(world):
    factory, seed = world
    customer_id, _, review_id = await seed()

    async def tap(stars: int) -> str:
        async with factory() as s:
            try:
                await service.edit_once(s, customer_id, review_id, ReviewEdit(rating=stars))
                await s.commit()
                return "edited"
            except ReviewEditUsedError:
                await s.rollback()
                return "used"

    results = await asyncio.gather(tap(1), tap(2), tap(3))
    assert sorted(results) == ["edited", "used", "used"]
    async with factory() as s:
        review = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one()
        events = (
            (await s.execute(select(ReviewEvent.kind).where(ReviewEvent.review_id == review_id)))
            .scalars()
            .all()
        )
    assert review.edit_count == 1 and events.count("edit") == 1


async def test_two_moderators_approving_one_review_count_it_once(world):
    factory, seed = world
    _, product_id, review_id = await seed(rating=5)

    async def approve(who: str) -> str:
        async with factory() as s:
            try:
                await service.moderate(s, who, review_id, ReviewStatus.APPROVED, None)
                await s.commit()
                return "approved"
            except InvalidReviewTransitionError:
                await s.rollback()
                return "late"

    results = await asyncio.gather(approve("a1"), approve("a2"))
    assert sorted(results) == ["approved", "late"]
    assert await tally(factory, product_id) == (5.0, 1, [0, 0, 0, 0, 1])


async def test_opposite_moves_at_once_leave_the_counters_matching_the_final_status(world):
    factory, seed = world
    _, product_id, review_id = await seed(status=ReviewStatus.APPROVED, rating=3)
    async with factory() as s:
        await s.execute(
            text("UPDATE products SET rating_3_count = 1 WHERE id = :p"), {"p": product_id}
        )
        await s.commit()

    async def move(to: ReviewStatus) -> ReviewStatus | None:
        async with factory() as s:
            try:
                await service.moderate(s, "admin", review_id, to, None)
                await s.commit()
                return to
            except InvalidReviewTransitionError:
                await s.rollback()
                return None

    await asyncio.gather(move(ReviewStatus.HIDDEN), move(ReviewStatus.PENDING))
    async with factory() as s:
        final = (await s.execute(select(Review.status).where(Review.id == review_id))).scalar_one()
    expected = (3.0, 1, [0, 0, 1, 0, 0]) if final == ReviewStatus.APPROVED else (None, 0, [0] * 5)
    assert await tally(factory, product_id) == expected


async def test_the_database_computes_count_and_average_from_the_counters(world):
    factory, seed = world
    _, product_id, _ = await seed()
    async with factory() as s:
        await s.execute(
            text("UPDATE products SET rating_1_count = 1, rating_5_count = 2 WHERE id = :p"),
            {"p": product_id},
        )
        await s.commit()
    avg, count, _ = await tally(factory, product_id)
    assert count == 3 and abs(avg - 3.67) < 0.01


async def test_a_counter_can_never_go_negative(world):
    factory, seed = world
    _, product_id, _ = await seed()
    async with factory() as s:
        with pytest.raises(IntegrityError):
            await s.execute(
                text("UPDATE products SET rating_2_count = -1 WHERE id = :p"), {"p": product_id}
            )
        await s.rollback()


async def test_the_database_refuses_a_second_review_a_second_edit_and_a_bad_rating(world):
    factory, seed = world
    customer_id, product_id, review_id = await seed()
    async with factory() as s:
        for sql in (
            "UPDATE reviews SET edit_count = 2 WHERE id = :r",
            "UPDATE reviews SET rating = 6 WHERE id = :r",
            "UPDATE reviews SET body = 'short' WHERE id = :r",
        ):
            with pytest.raises(IntegrityError):
                await s.execute(text(sql), {"r": review_id})
            await s.rollback()
        original = (await s.execute(select(Review).where(Review.id == review_id))).scalar_one()
        clone = Review(
            customer_id=customer_id,
            product_id=product_id,
            order_id=original.order_id,
            rating=5,
            body="A second review of the same product.",
            author_name="Ada L.",
            submitted_at=datetime.now(UTC),
            edit_until=datetime.now(UTC),
        )
        s.add(clone)
        with pytest.raises(IntegrityError):
            await s.flush()
        await s.rollback()
