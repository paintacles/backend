"""Postgres-only concurrency proof for payments (row locks, durable intent).

Run against a migrated database (alembic upgrade head):
  DATABASE_URL=postgresql+asyncpg://... .venv/bin/python scripts/verify_payments_concurrency.py

SQLite cannot prove any of this: it ignores FOR UPDATE. Real sessions on separate
connections race the webhook path, the sweep, double-pays and over-refunds.
"""

import asyncio
import os
import sys
import uuid

if not os.environ.get("DATABASE_URL", "").startswith("postgresql"):
    raise SystemExit("DATABASE_URL must point at a migrated Postgres database")
os.environ.setdefault("SECRET_KEY", "dev-only-test-secret-padded-to-32b")
os.environ.setdefault("REQUIRE_VERIFIED_EMAIL", "false")  # this script is about money, not signup
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx2
from sqlalchemy import func, select

from core.db import async_session_factory, engine
from domains.billing.models import Invoice
from domains.fulfillment.adapters import registry as adapter_registry
from domains.fulfillment.adapters.test_adapter import TestAdapter
from domains.ops.models import DeadLetter, TaskOutbox
from domains.orders.models import OrderEvent
from domains.payments import registry
from domains.payments import service as payments_service
from domains.payments.models import PaymentReview, PaymentTransaction
from domains.payments.providers import ChargeResult
from main import app
from tests.support import ScriptedProvider, add_admin, make_order, pay_body, register

adapter_registry.get = lambda name: TestAdapter()  # no live provider calls from this script
failures: list[str] = []


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


class SlowProvider(ScriptedProvider):
    async def charge(self, *, request):
        await asyncio.sleep(0.4)  # hold the attempt open so a second request collides with it
        return await super().charge(request=request)


async def count(model, *where) -> int:
    async with async_session_factory() as s:
        return await s.scalar(select(func.count()).select_from(model).where(*where)) or 0


async def main() -> None:
    async with async_session_factory() as s:
        _, admin = await add_admin(s, role="owner")
        await s.commit()
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://t", timeout=30
    ) as c:
        # 1) webhook + sweep + duplicate events racing on ONE payment -> exactly one confirm
        provider = ScriptedProvider()
        registry.set_provider(provider)
        h = await register(c)
        order = await make_order(c, h, admin)
        provider.next_charge = [
            ChargeResult(
                status="requires_action",
                next_action={"type": "redirect_url", "url": "https://b.example/3ds"},
            )
        ]
        r = await c.post(f"/api/v1/payments/orders/{order['id']}/pay", json=pay_body(), headers=h)
        pay = r.json()
        async with async_session_factory() as s:
            txn = (
                await s.execute(
                    select(PaymentTransaction).where(
                        PaymentTransaction.payment_id == uuid.UUID(pay["id"])
                    )
                )
            ).scalar_one()
        provider.settle(txn.provider_ref)

        async def event() -> str:
            async with async_session_factory() as s:
                p = await payments_service.apply_charge_event(
                    s,
                    provider_ref=txn.provider_ref,
                    reference=txn.reference,
                    actor="provider:flutterwave",
                )
                await s.commit()
                return p.status.value

        async def sweep() -> str:
            from datetime import UTC, datetime, timedelta

            async with async_session_factory() as s:
                await payments_service.reconcile(s, now=datetime.now(UTC) + timedelta(hours=1))
                await s.commit()
                return "swept"

        results = await asyncio.gather(
            *[event() for _ in range(8)], sweep(), sweep(), return_exceptions=True
        )
        errors = [x for x in results if isinstance(x, Exception)]
        check("no exception under 10-way race", not errors, errors[:2])
        check(
            "one invoice",
            await count(Invoice) >= 1
            and await count(Invoice, Invoice.order_id == uuid.UUID(order["id"])) == 1,
        )
        paid_events = await count(
            OrderEvent, OrderEvent.order_id == uuid.UUID(order["id"]), OrderEvent.kind == "PAID"
        )
        check("exactly one 'paid' order event", paid_events == 1, paid_events)
        check(
            "one receipt email queued",
            await count(TaskOutbox, TaskOutbox.dedupe_key.like("invoice:%")) >= 1,
        )
        o = await c.get(f"/api/v1/orders/{order['id']}", headers=h)
        check("order paid", o.json()["status"] == "paid")

        # 2) simultaneous double-pay -> one provider charge
        slow = SlowProvider()
        registry.set_provider(slow)
        h2 = await register(c)
        order2 = await make_order(c, h2, admin)
        url = f"/api/v1/payments/orders/{order2['id']}/pay"
        a, b = await asyncio.gather(
            c.post(url, json=pay_body(), headers=h2), c.post(url, json=pay_body(), headers=h2)
        )
        codes = sorted([a.status_code, b.status_code])
        check(
            "double pay: one charge reached the provider",
            len(slow.charge_calls) == 1,
            len(slow.charge_calls),
        )
        check(
            "double pay: 201 + (201 replay | 409 in-progress)",
            codes in ([201, 201], [201, 409]),
            codes,
        )
        check(
            "double pay: exactly one invoice",
            await count(Invoice, Invoice.order_id == uuid.UUID(order2["id"])) == 1,
        )

        # 3) approvals racing: same request twice, and request vs direct admin refund
        provider3 = ScriptedProvider()
        registry.set_provider(provider3)
        h3 = await register(c)
        order3 = await make_order(c, h3, admin, qty=2)
        pay3 = (
            await c.post(f"/api/v1/payments/orders/{order3['id']}/pay", json=pay_body(), headers=h3)
        ).json()
        part = order3["total_minor"] * 7 // 10
        decision = {"reason": "Reviewed and agreed by finance", "confirmed": True}
        asked = (
            await c.post(
                f"/api/v1/payments/{pay3['id']}/refund-requests",
                json={"amount_minor": part, "reason": "preference"},
                headers=h3,
            )
        ).json()
        approve = f"/api/v1/payments/admin/refund-requests/{asked['id']}/approve"
        ra, rb = await asyncio.gather(
            c.post(approve, json=decision, headers=admin),
            c.post(approve, json=decision, headers=admin),
        )
        check(
            "same request approved twice: one wins, one 409",
            sorted([ra.status_code, rb.status_code]) == [200, 409],
            [ra.status_code, rb.status_code],
        )
        check(
            "provider refunded exactly once",
            len(provider3.refund_calls) == 1,
            len(provider3.refund_calls),
        )

        order4 = await make_order(c, h3, admin, qty=2)
        pay4 = (
            await c.post(f"/api/v1/payments/orders/{order4['id']}/pay", json=pay_body(), headers=h3)
        ).json()
        part4 = order4["total_minor"] * 7 // 10
        asked4 = (
            await c.post(
                f"/api/v1/payments/{pay4['id']}/refund-requests",
                json={"amount_minor": part4, "reason": "preference"},
                headers=h3,
            )
        ).json()
        direct = {"amount_minor": part4, "refund_reason": "lost", **decision}
        rc, rd = await asyncio.gather(
            c.post(
                f"/api/v1/payments/admin/refund-requests/{asked4['id']}/approve",
                json=decision,
                headers=admin,
            ),
            c.post(f"/api/v1/payments/admin/{pay4['id']}/refunds", json=direct, headers=admin),
        )
        check(
            "request vs direct 70% refunds: one accepted, one over_refund",
            sorted([rc.status_code, rd.status_code]) in ([200, 409], [201, 409]),
            [rc.status_code, rd.status_code],
        )
        reserved = 0
        async with async_session_factory() as s:
            rows = (
                (
                    await s.execute(
                        select(PaymentTransaction).where(
                            PaymentTransaction.payment_id == uuid.UUID(pay4["id"]),
                            PaymentTransaction.kind == "refund",
                        )
                    )
                )
                .scalars()
                .all()
            )
            reserved = sum(
                t.amount_minor for t in rows if t.status in ("initiated", "pending", "succeeded")
            )
        check("reserved refunds <= captured", reserved <= order4["total_minor"], reserved)

        # 4) one mismatch flagged by racing events and sweeps -> exactly one review, one alert
        provider4 = ScriptedProvider()
        registry.set_provider(provider4)
        h4 = await register(c)
        order5 = await make_order(c, h4, admin)
        provider4.next_charge = [
            ChargeResult(
                status="requires_action",
                next_action={"type": "redirect_url", "url": "https://b.example/3ds"},
            )
        ]
        pay5 = (
            await c.post(f"/api/v1/payments/orders/{order5['id']}/pay", json=pay_body(), headers=h4)
        ).json()
        async with async_session_factory() as s:
            txn5 = (
                await s.execute(
                    select(PaymentTransaction).where(
                        PaymentTransaction.payment_id == uuid.UUID(pay5["id"])
                    )
                )
            ).scalar_one()
        provider4.settle(txn5.provider_ref, amount_minor=1)

        async def flag() -> str:
            async with async_session_factory() as s:
                p = await payments_service.apply_charge_event(
                    s, provider_ref=txn5.provider_ref, actor="provider:flutterwave"
                )
                await s.commit()
                return p.status.value

        flagged = await asyncio.gather(
            *[flag() for _ in range(8)], sweep(), sweep(), return_exceptions=True
        )
        check(
            "mismatch race: no exception",
            not [x for x in flagged if isinstance(x, Exception)],
            [x for x in flagged if isinstance(x, Exception)][:2],
        )
        check(
            "mismatch race: exactly one review",
            await count(PaymentReview, PaymentReview.payment_id == uuid.UUID(pay5["id"])) == 1,
        )
        check(
            "mismatch race: one alert, raised once",
            await count(
                DeadLetter,
                DeadLetter.task_name == "payments.charge_mismatch",
                DeadLetter.dedupe_key.like(f"{pay5['id']}:%"),
                DeadLetter.attempts == 1,
            )
            == 1,
        )
        async with async_session_factory() as s:
            review = (
                await s.execute(
                    select(PaymentReview).where(PaymentReview.payment_id == uuid.UUID(pay5["id"]))
                )
            ).scalar_one()

        # 5) conflicting decisions racing on one review -> exactly one is accepted
        decide = f"/api/v1/payments/admin/reviews/{review.id}"
        body = {"reason": "Checked against the provider", "confirmed": True}
        answers = await asyncio.gather(
            c.post(f"{decide}/refund", json=body, headers=admin),
            c.post(f"{decide}/refund", json=body, headers=admin),
            c.post(f"{decide}/close-external", json=body, headers=admin),
        )
        codes = sorted(a.status_code for a in answers)
        check("review race: one decision wins, the rest 409", codes == [200, 409, 409], codes)
        final = (await c.get(decide, headers=admin)).json()
        check(
            "review race: provider refunded at most once, and only if the refund won",
            len(provider4.refund_calls) == (1 if final["status"] == "refunding" else 0),
            (final["status"], len(provider4.refund_calls)),
        )
        check(
            "review race: refund rows match the outcome",
            await count(
                PaymentTransaction,
                PaymentTransaction.payment_id == uuid.UUID(pay5["id"]),
                PaymentTransaction.kind == "refund",
            )
            == len(provider4.refund_calls),
        )

    registry.set_provider(None)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL CONCURRENCY CHECKS PASSED")
