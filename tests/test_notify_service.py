"""The notify domain: send ledger, suppression list, customer choices, provider feedback."""

import uuid

import pytest
from sqlalchemy import func, select

from domains.customers.models import Customer
from domains.notify import service
from domains.notify.models import (
    CustomerEmailPreference,
    EmailSuppression,
    NotificationLog,
    NotificationStatus,
    SuppressionReason,
)
from domains.notify.registry import (
    ACCOUNT_SECURITY,
    CATEGORY_DEFAULTS,
    MARKETING,
    ORDER_UPDATES,
    TEMPLATE_META,
    TEMPLATES,
)
from shared.notify import EmailMessage, NotificationPort, NotifyError
from shared.notify import TestNotifier as Sink


async def make_customer(db, *, marketing: bool = False) -> Customer:
    customer = Customer(
        email=f"c-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="x",
        phone="+14155550100",
        marketing_emails=marketing,
    )
    db.add(customer)
    await db.flush()
    return customer


async def log_row(db, key: str) -> NotificationLog:
    return (
        await db.execute(select(NotificationLog).where(NotificationLog.dedupe_key == key))
    ).scalar_one()


SEND = {
    "to_email": "a@example.com",
    "to_name": "A",
    "subject": "s",
    "html": "<p>h</p>",
    "text": "t",
}


# -- the send ledger -----------------------------------------------------------------------------


async def test_a_claim_is_recorded_as_claimed_not_as_a_failure(db):
    assert await service.should_send(db, "email", "k1") is True
    row = await log_row(db, "k1")
    assert row.status == NotificationStatus.CLAIMED and row.error is None


async def test_a_sent_key_is_never_sent_again(db):
    port = Sink()
    assert await service.send_email(db, port, dedupe_key="k2", **SEND) == "test_1"
    assert await service.send_email(db, port, dedupe_key="k2", **SEND) is None
    assert len(port.sent) == 1
    assert (await log_row(db, "k2")).status == NotificationStatus.SENT


class Failing(NotificationPort):
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def send_email(self, message: EmailMessage) -> str:
        raise self.error


async def test_a_failed_send_leaves_the_key_sendable_for_the_retry(db):
    with pytest.raises(NotifyError):
        await service.send_email(db, Failing(NotifyError("brevo down")), dedupe_key="k3", **SEND)
    await service.mark_failed(db, "email", "k3", "brevo down")
    row = await log_row(db, "k3")
    assert row.status == NotificationStatus.FAILED and row.error == "brevo down"

    port = Sink()
    assert await service.send_email(db, port, dedupe_key="k3", **SEND) == "test_1"
    row = await log_row(db, "k3")
    assert row.status == NotificationStatus.SENT and row.error is None


async def test_mark_failed_never_downgrades_a_sent_key_or_invents_one(db):
    await service.send_email(db, Sink(), dedupe_key="k4", **SEND)
    await service.mark_failed(db, "email", "k4", "late failure")
    assert (await log_row(db, "k4")).status == NotificationStatus.SENT
    await service.mark_failed(db, "email", "never-claimed", "x")
    count = await db.scalar(
        select(func.count())
        .select_from(NotificationLog)
        .where(NotificationLog.dedupe_key == "never-claimed")
    )
    assert count == 0


def test_the_ledger_keeps_provider_messages_but_only_the_type_of_anything_else():
    assert service.failure_label(NotifyError("brevo send failed: 400 invalid_parameter")) == (
        "brevo send failed: 400 invalid_parameter"
    )
    assert service.failure_label(ValueError("alice@example.com is not valid")) == "ValueError"


# -- suppression ---------------------------------------------------------------------------------


async def test_suppressing_an_address_is_idempotent_and_case_blind(db):
    assert await service.suppress(db, "Bob@Example.com", SuppressionReason.HARD_BOUNCE, "m1")
    assert not await service.suppress(db, " bob@example.COM ", SuppressionReason.HARD_BOUNCE, "m2")
    rows = (await db.execute(select(EmailSuppression))).scalars().all()
    assert [(r.email, r.reason) for r in rows] == [
        ("bob@example.com", SuppressionReason.HARD_BOUNCE)
    ]


async def test_an_unsubscribe_is_strengthened_by_a_later_bounce_but_never_weakened(db):
    await service.suppress(db, "c@example.com", SuppressionReason.UNSUBSCRIBE, "m1")
    await service.suppress(db, "c@example.com", SuppressionReason.COMPLAINT, "m2")
    assert (await service.get_suppression(db, "c@example.com")).reason == (
        SuppressionReason.COMPLAINT
    )
    await service.suppress(db, "c@example.com", SuppressionReason.UNSUBSCRIBE, "m3")
    assert (await service.get_suppression(db, "c@example.com")).reason == (
        SuppressionReason.COMPLAINT
    )


async def test_lifting_a_suppression_removes_it_and_unknown_ids_are_none(db):
    await service.suppress(db, "d@example.com", SuppressionReason.BLOCKED, None)
    row = await service.get_suppression(db, "d@example.com")
    assert (await service.lift_suppression(db, row.id)).email == "d@example.com"
    assert await service.get_suppression(db, "d@example.com") is None
    assert await service.lift_suppression(db, uuid.uuid4()) is None


# -- what may be written to whom: every template, every kind of block -----------------------------


@pytest.mark.parametrize("template", TEMPLATES)
async def test_a_hard_bounce_stops_every_template(db, template):
    await service.suppress(db, "gone@example.com", SuppressionReason.HARD_BOUNCE, None)
    reason = await service.skip_reason(
        db, template=template, to_email="gone@example.com", customer_id=None
    )
    assert reason == "suppressed:hard_bounce"


@pytest.mark.parametrize("template", TEMPLATES)
async def test_an_unsubscribe_stops_optional_mail_only(db, template):
    await service.suppress(db, "u@example.com", SuppressionReason.UNSUBSCRIBE, None)
    reason = await service.skip_reason(
        db, template=template, to_email="u@example.com", customer_id=None
    )
    assert (reason is None) == TEMPLATE_META[template].mandatory


@pytest.mark.parametrize("template", TEMPLATES)
async def test_a_customers_choice_only_ever_changes_optional_templates(db, template):
    customer = await make_customer(db)
    await service.set_category(db, customer.id, ORDER_UPDATES, False)
    reason = await service.skip_reason(
        db, template=template, to_email=customer.email, customer_id=customer.id
    )
    meta = TEMPLATE_META[template]
    if meta.mandatory:
        assert reason is None
    elif meta.category == ORDER_UPDATES:
        assert reason == "preference:order_updates"
    elif meta.category == MARKETING:
        assert reason == "preference:marketing"  # opt-in: this customer never agreed
    else:
        assert reason is None


async def test_an_unknown_customer_gets_each_category_default(db):
    assert await service.category_enabled(db, None, ORDER_UPDATES) is True
    assert await service.category_enabled(db, None, MARKETING) is False
    assert await service.category_enabled(db, uuid.uuid4(), MARKETING) is False


# -- preferences -----------------------------------------------------------------------------------


async def test_a_choice_equal_to_the_default_is_stored_as_no_row(db):
    customer = await make_customer(db)
    await service.set_category(db, customer.id, ORDER_UPDATES, False)
    assert await db.scalar(select(func.count()).select_from(CustomerEmailPreference)) == 1
    await service.set_category(db, customer.id, ORDER_UPDATES, True)
    assert await db.scalar(select(func.count()).select_from(CustomerEmailPreference)) == 0
    assert await service.category_enabled(db, customer.id, ORDER_UPDATES) is True


async def test_switching_a_category_twice_updates_one_row(db):
    customer = await make_customer(db)
    await service.set_category(db, customer.id, ORDER_UPDATES, False)
    await service.set_category(db, customer.id, ORDER_UPDATES, False)
    assert await db.scalar(select(func.count()).select_from(CustomerEmailPreference)) == 1


async def test_marketing_and_unknown_categories_are_not_stored_as_preferences(db):
    customer = await make_customer(db)
    for category in (MARKETING, ACCOUNT_SECURITY, "nonsense"):
        with pytest.raises(ValueError):
            await service.set_category(db, customer.id, category, False)


async def test_marketing_is_read_from_the_customer_row(db):
    customer = await make_customer(db, marketing=True)
    assert await service.category_enabled(db, customer.id, MARKETING) is True
    assert await service.customer_preferences(db, customer.id) == {
        ORDER_UPDATES: True,
        MARKETING: True,
        "reviews": True,
        "wishlist_alerts": True,
    }


async def test_the_new_categories_start_on_and_a_default_choice_stores_no_row(db):
    customer = await make_customer(db)
    for category in ("reviews", "wishlist_alerts"):
        assert await service.category_enabled(db, customer.id, category) is True
        await service.set_category(db, customer.id, category, False)
        assert await service.category_enabled(db, customer.id, category) is False
        await service.set_category(db, customer.id, category, True)
        assert await service.category_enabled(db, customer.id, category) is True
    rows = await db.execute(
        select(func.count())
        .select_from(CustomerEmailPreference)
        .where(CustomerEmailPreference.customer_id == customer.id)
    )
    assert rows.scalar_one() == 0


# -- provider feedback -----------------------------------------------------------------------------


async def sent_row(db, key="evt", ref="<202610.abc@smtp-relay.mailin.fr>"):
    await service.should_send(db, "email", key)
    await service.mark_sent(db, "email", key, ref)
    return await log_row(db, key)


async def test_a_delivered_event_stamps_the_ledger_row(db):
    row = await sent_row(db)
    outcome = await service.record_provider_event(
        db, event="delivered", provider_ref="<202610.abc@smtp-relay.mailin.fr>", email=None
    )
    assert outcome == "updated"
    assert row.delivered_at is not None and row.last_event == "delivered"


async def test_a_reference_matches_with_or_without_angle_brackets(db):
    row = await sent_row(db)
    await service.record_provider_event(
        db, event="delivered", provider_ref="202610.abc@smtp-relay.mailin.fr", email=None
    )
    assert row.delivered_at is not None


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        ("hard_bounce", SuppressionReason.HARD_BOUNCE),
        ("invalid_email", SuppressionReason.HARD_BOUNCE),
        ("blocked", SuppressionReason.BLOCKED),
        ("spam", SuppressionReason.COMPLAINT),
    ],
)
async def test_a_dead_or_complaining_address_is_suppressed(db, event, reason):
    row = await sent_row(db)
    outcome = await service.record_provider_event(
        db, event=event, provider_ref=row.provider_ref, email="Dead@Example.com"
    )
    assert outcome == "suppressed"
    assert (await service.get_suppression(db, "dead@example.com")).reason == reason


@pytest.mark.parametrize("event", ["soft_bounce", "deferred", "opened", "click", "request"])
async def test_events_that_do_not_condemn_the_address_leave_the_list_alone(db, event):
    row = await sent_row(db)
    await service.record_provider_event(
        db, event=event, provider_ref=row.provider_ref, email="ok@example.com"
    )
    assert await service.get_suppression(db, "ok@example.com") is None
    assert row.last_event == event


async def test_a_late_delivered_event_cannot_undo_a_bounce(db):
    row = await sent_row(db)
    await service.record_provider_event(
        db, event="hard_bounce", provider_ref=row.provider_ref, email="x@example.com"
    )
    await service.record_provider_event(
        db, event="delivered", provider_ref=row.provider_ref, email=None
    )
    assert row.bounced_at is not None and row.delivered_at is None
    assert row.last_event == "hard_bounce"


async def test_the_same_event_twice_changes_nothing_the_second_time(db):
    row = await sent_row(db)
    args = {"event": "hard_bounce", "provider_ref": row.provider_ref, "email": "y@example.com"}
    await service.record_provider_event(db, **args)
    first = row.bounced_at
    await service.record_provider_event(db, **args)
    assert row.bounced_at == first
    assert await db.scalar(select(func.count()).select_from(EmailSuppression)) == 1


async def test_an_event_for_an_unknown_message_is_ignored_but_still_suppresses_a_bounce(db):
    assert (
        await service.record_provider_event(
            db, event="delivered", provider_ref="<nope>", email="z@example.com"
        )
        == "ignored"
    )
    assert (
        await service.record_provider_event(
            db, event="hard_bounce", provider_ref="<nope>", email="z@example.com"
        )
        == "suppressed"
    )


def test_every_optional_category_has_a_default():
    optional = {m.category for m in TEMPLATE_META.values() if not m.mandatory}
    assert optional <= set(CATEGORY_DEFAULTS)


async def test_an_unknown_template_is_a_programming_error_not_a_silent_send(db):
    with pytest.raises(ValueError, match="unknown template"):
        await service.skip_reason(db, template="nope", to_email="a@example.com", customer_id=None)
