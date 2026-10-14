"""Dead letters are upserted by (task, key). Two sweeps alerting on the same stuck item at
once must both succeed: the loser of the insert race updates the winner's row instead of
crashing its whole batch with a unique violation."""

from sqlalchemy import func, select

from domains.ops import service as ops_service
from domains.ops.models import DeadLetter


async def test_losing_the_insert_race_updates_the_winners_row(db, monkeypatch):
    first = await ops_service.record_failure(
        db, "payments.reconcile_refund", "k1", "boom", {"a": 1}
    )
    assert first.attempts == 1

    real_find = ops_service._find
    calls = {"n": 0}

    async def blind_first_time(*args, **kwargs):
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_find(*args, **kwargs)

    # Simulate the race: this caller looked before the other one inserted.
    monkeypatch.setattr(ops_service, "_find", blind_first_time)
    second = await ops_service.record_failure(
        db, "payments.reconcile_refund", "k1", "again", {"a": 2}
    )

    assert second.id == first.id and second.attempts == 2 and second.last_error == "again"
    assert second.payload == {"a": 2}
    total = await db.scalar(
        select(func.count()).select_from(DeadLetter).where(DeadLetter.dedupe_key == "k1")
    )
    assert total == 1


async def test_repeat_failures_still_upsert_and_distinct_keys_stay_distinct(db):
    for _ in range(3):
        row = await ops_service.record_failure(db, "t", "same", "e")
    other = await ops_service.record_failure(db, "t", "other", "e")
    assert row.attempts == 3 and other.attempts == 1 and other.id != row.id
