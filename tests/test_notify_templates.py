"""The template registry: what each email is, and the line between optional and mandatory."""

import pytest

from shared.notify_templates import (
    ACCOUNT_SECURITY,
    ADMIN,
    CATEGORY_DEFAULTS,
    CUSTOMER,
    ORDER_MONEY,
    ORDER_UPDATES,
    STAFF,
    TEMPLATE_META,
    TEMPLATES,
    render,
)


def test_there_are_twenty_four_templates_and_each_is_described():
    assert len(TEMPLATES) == 24
    assert set(TEMPLATES) == set(TEMPLATE_META)


@pytest.mark.parametrize("template", TEMPLATES)
def test_render_knows_every_registered_template(template):
    """An empty context makes a real template fail on a missing field, never on an unknown name."""
    try:
        render(template, {})
    except ValueError as exc:
        assert "unknown template" not in str(exc)
    except KeyError:
        pass


def test_the_only_optional_emails_are_shipping_updates():
    """Receipts, refunds, cancellations and everything about the account are not a choice.
    Making one optional is a product decision: change this test with it."""
    optional = {name for name, meta in TEMPLATE_META.items() if not meta.mandatory}
    assert optional == {"order_shipped", "order_delivered"}
    assert {TEMPLATE_META[name].category for name in optional} == {ORDER_UPDATES}


def test_who_receives_what_follows_the_template_name():
    for name, meta in TEMPLATE_META.items():
        if name.startswith("admin_"):
            assert (meta.audience, meta.category, meta.mandatory) == (STAFF, ADMIN, True)
        elif name.startswith("account_"):
            assert (meta.audience, meta.category, meta.mandatory) == (
                CUSTOMER,
                ACCOUNT_SECURITY,
                True,
            )
        else:
            assert meta.audience == CUSTOMER


def test_money_emails_are_mandatory():
    for name in (
        "order_confirmation",
        "order_receipt",
        "order_cancelled",
        "credit_note_issued",
        "refund_approved",
        "refund_declined",
        "charge_returned",
    ):
        assert TEMPLATE_META[name].category == ORDER_MONEY and TEMPLATE_META[name].mandatory


def test_marketing_is_opt_in_and_order_updates_are_opt_out():
    assert CATEGORY_DEFAULTS == {"order_updates": True, "marketing": False}
