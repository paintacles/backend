"""The scheduled and serverless paths of reviews and the wishlist, the delivery hook's failure
handling, the ways ratings could be written, and what the account export carries."""

import inspect
import re
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from domains.notify.models import CustomerEmailPreference
from domains.ops.models import DeadLetter
from domains.reviews.models import ReviewRequest
from tests.reviews_support import shopper
from tests.rewards_support import C

SECRET = {"X-Task-Secret": "pull-secret-for-tests"}

SWEEPS = [
    (
        "sync.wishlist_digest",
        "/internal/sync/wishlist-digest",
        "20 10-15 * * 6",
        "wishlist_digests",
    ),
    ("sync.review_requests", "/internal/sync/review-requests", "30 9 * * *", "review_requests"),
    ("sync.review_aggregates", "/internal/sync/review-aggregates", "15 4 * * *", "checked"),
]


async def test_each_sweep_is_scheduled_registered_and_served_without_a_worker(client, monkeypatch):
    from workers import scheduler
    from workers.taskiq_app import broker
    from workers.tasks import sync

    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    source = inspect.getsource(scheduler.main)
    for task, path, cron, report_key in SWEEPS:
        name = task.split(".")[1]
        assert broker.find_task(task) is getattr(sync, name), task
        assert f'sync.{name}.schedule_by_cron(source, "{cron}")' in source, task
        assert (await client.post(path)).status_code == 401
        assert (await client.post(path, headers={"X-Task-Secret": "wrong"})).status_code == 401
        ok = await client.post(path, headers=SECRET)
        assert ok.status_code == 200 and report_key in ok.json(), (path, ok.text)


async def test_the_review_sweeps_report_what_they_did(client, monkeypatch):
    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    requests = (await client.post("/internal/sync/review-requests", headers=SECRET)).json()
    assert requests == {"review_requests": 0, "review_reminders": 0, "skipped": 0}
    aggregates = (await client.post("/internal/sync/review-aggregates", headers=SECRET)).json()
    assert set(aggregates) == {"checked", "repaired"}


async def test_a_failure_opening_the_review_window_never_blocks_the_delivery(
    client, db, admin_headers, scripted, monkeypatch
):
    from domains.fulfillment import service as fulfillment_service
    from domains.fulfillment.models import Fulfillment, FulfillmentStatus
    from domains.reviews import service as reviews_service
    from tests.support import register
    from tests.test_order_hold import _aware, _paid, _row

    h = await register(client)
    order, _ = await _paid(client, db, h, admin_headers)
    due = _aware((await _row(db, order["id"])).fulfillment_release_at)
    await fulfillment_service.release_order(db, UUID(order["id"]), due + timedelta(minutes=1))
    fulfillment = (await db.execute(select(Fulfillment))).scalar_one()

    async def broken(*args, **kwargs):
        raise RuntimeError("review tables are unavailable")

    monkeypatch.setattr(reviews_service, "open_requests_for_order", broken)
    for status in ("shipped", "delivered"):
        await fulfillment_service.apply_update(
            db,
            fulfillment.provider,
            fulfillment.provider_order_id,
            status,
            actor="provider:test",
            tracking_number="TRK1",
            carrier="DHL",
        )
    await db.refresh(fulfillment)
    assert fulfillment.status == FulfillmentStatus.DELIVERED
    failure = (
        await db.execute(select(DeadLetter).where(DeadLetter.task_name == "reviews.open_requests"))
    ).scalar_one()
    assert failure.dedupe_key == order["id"] and "unavailable" in failure.last_error
    assert (await db.execute(select(ReviewRequest))).first() is None


def test_only_the_reviews_repository_writes_rating_counters_and_the_product_api_cannot():
    from domains.catalog.schemas import ProductUpdate

    assert not any(f.startswith("rating") for f in ProductUpdate.model_fields)
    root = Path(__file__).resolve().parent.parent
    write = re.compile(r"\.(rating_avg|rating_count|rating_[1-5]_count)\s*(\+|-)?=(?!=)")
    guarded = re.compile(r"values\(\s*\*{0,2}[^)]*rating_[1-5]_count")
    offenders = []
    for folder in ("domains", "workers", "core", "main.py"):
        base = root / folder
        files = [base] if base.is_file() else list(base.rglob("*.py"))
        for path in files:
            relative = path.relative_to(root).as_posix()
            if relative == "domains/reviews/repository.py":
                continue
            text = path.read_text(encoding="utf-8")
            if write.search(text) or guarded.search(text):
                offenders.append(relative)
    assert offenders == []


async def test_the_export_lists_every_email_choice_and_deletion_removes_them(
    client, admin_headers, db
):
    from datetime import UTC, datetime

    from sqlalchemy import update

    from domains.orders.models import Order

    h, cid = await shopper(client)
    prefs = f"{C}/me/email-preferences"
    assert (await client.patch(prefs, json={"reviews": False}, headers=h)).status_code == 200
    assert (
        await client.patch(prefs, json={"wishlist_alerts": False}, headers=h)
    ).status_code == 200
    exported = await client.post(f"{C}/me/export", json={"password": "correct-horse-12"}, headers=h)
    assert exported.status_code == 200, exported.text[:300]
    choices = exported.json()["email_preferences"]
    assert choices["reviews"] is False and choices["wishlist_alerts"] is False
    assert choices["order_updates"] is True
    stored = (
        (
            await db.execute(
                select(CustomerEmailPreference.category).where(
                    CustomerEmailPreference.customer_id == cid
                )
            )
        )
        .scalars()
        .all()
    )
    assert sorted(stored) == ["reviews", "wishlist_alerts"]
    await db.execute(update(Order).values(updated_at=datetime.now(UTC) - timedelta(days=400)))
    gone = await client.post(
        f"{C}/me/deletion", json={"password": "correct-horse-12", "confirm": True}, headers=h
    )
    assert gone.status_code in (200, 204), gone.text[:200]
    left = (
        await db.execute(
            select(CustomerEmailPreference).where(CustomerEmailPreference.customer_id == cid)
        )
    ).first()
    assert left is None
