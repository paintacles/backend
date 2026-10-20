"""Dual runner: the payment sweep and receipts behave identically under taskiq
(worker mode) and the serverless pull routes (route mode)."""

import inspect

import pytest

from tests.support import make_order, pay_body, register


@pytest.fixture
def pull_secret(monkeypatch):
    monkeypatch.setenv("TASK_PULL_SECRET", "pull-secret-for-tests")
    return {"X-Task-Secret": "pull-secret-for-tests"}


async def test_route_requires_secret_before_doing_any_work(client, monkeypatch, pull_secret):
    from workers.tasks import sync

    calls = []

    async def fake_sweep(db, limit=50):
        calls.append(db)
        return {"errors": 0}

    monkeypatch.setattr(sync, "run_reconcile_payments", fake_sweep)
    url = "/internal/sync/reconcile-payments"

    assert (await client.post(url)).status_code == 401
    assert (await client.post(url, headers={"X-Task-Secret": "wrong"})).status_code == 401
    assert calls == []  # no work, no queries, on a bad secret

    ok = await client.post(url, headers=pull_secret)
    assert ok.status_code == 200 and ok.json() == {"errors": 0} and len(calls) == 1


async def test_route_unconfigured_fails_closed(client, monkeypatch):
    monkeypatch.delenv("TASK_PULL_SECRET", raising=False)
    r = await client.post("/internal/sync/reconcile-payments", headers={"X-Task-Secret": ""})
    assert r.status_code == 503 and r.json()["error"]["code"] == "pull_unconfigured"


async def test_route_executes_the_real_sweep(client, db, admin_headers, scripted, pull_secret):
    from domains.payments.providers import ChargeResult
    from tests.test_payments_async import REDIRECT, _pay

    h = await register(client)
    scripted.next_charge = [ChargeResult(status="requires_action", next_action=REDIRECT)]
    order = await make_order(client, h, admin_headers)
    await _pay(client, h, order["id"])
    r = await client.post("/internal/sync/reconcile-payments", headers=pull_secret)
    assert r.status_code == 200
    assert set(r.json()) == {
        "charges_confirmed", "charges_failed", "charges_waiting",
        "refunds_settled", "refunds_waiting", "invoices_backfilled", "skipped", "errors",
    }  # fmt: skip
    assert r.json()["errors"] == 0


async def test_worker_wrapper_runs_the_same_function_and_commits(monkeypatch):
    """The taskiq task body is the shared function wrapped in its own session."""
    from workers.tasks import sync

    events = []

    class FakeSession:
        async def commit(self):
            events.append("commit")

        async def rollback(self):
            events.append("rollback")

    class FakeFactory:
        async def __aenter__(self):
            return FakeSession()

        async def __aexit__(self, *exc):
            return False

    async def fake_sweep(db, limit=50):
        events.append(("sweep", type(db).__name__))
        return {"errors": 0}

    monkeypatch.setattr(sync, "async_session_factory", lambda: FakeFactory())
    monkeypatch.setattr(sync, "run_reconcile_payments", fake_sweep)
    assert await sync.run_payments_wrapper() == {"errors": 0}
    assert events == [("sweep", "FakeSession"), "commit"]


def test_taskiq_task_is_registered_and_scheduled():
    from workers import scheduler
    from workers.taskiq_app import broker
    from workers.tasks import sync

    assert broker.find_task("sync.reconcile_payments") is sync.reconcile_payments
    assert sync.reconcile_payments.original_func is sync.run_payments_wrapper
    src = inspect.getsource(scheduler.main)
    assert 'sync.reconcile_payments.schedule_by_cron(source, "*/10 * * * *")' in src
    # route mode mirrors it
    import domains.ops.router as ops_router

    assert "/internal/sync/reconcile-payments" in {r.path for r in ops_router.router.routes}
    assert "run_reconcile_payments" in inspect.getsource(ops_router.pull_reconcile_payments)


async def test_receipt_email_rides_the_existing_outbox_task_in_both_modes(
    client, db, admin_headers
):
    """Receipts reuse notify.send_email: already relayed by taskiq and executed by run_pulled,
    and the payload binds to run_send_email's signature (no new task name to register)."""
    from sqlalchemy import select

    from domains.ops.models import TaskOutbox
    from workers import runner
    from workers.tasks import relay
    from workers.tasks.notify import run_send_email

    h = await register(client)
    order = await make_order(client, h, admin_headers)
    await client.post(f"/api/v1/payments/orders/{order['id']}/pay", json=pay_body(), headers=h)
    rows = (
        (
            await db.execute(
                select(TaskOutbox).where(TaskOutbox.dedupe_key.like("invoice:%:receipt"))
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.task_name == "notify.send_email"
    assert row.task_name in runner._LOCAL and row.task_name in relay._TASKS
    inspect.signature(run_send_email).bind(**row.payload)  # raises TypeError on any drift
    assert row.payload["to_email"].endswith("@example.com") and "<table" in row.payload["html"]
    assert row.status.value == "pending"  # committed atomically with the invoice
