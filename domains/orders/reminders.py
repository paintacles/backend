"""One reminder email about a cart left alone.

It is a nudge, not an offer: the email lists what is in the cart at today's prices and offers
nothing (no discount, no countdown, no "your cart expires"). It goes only to customers who agreed
to promotional email, and only if the cart still has something that can be bought.

A cart is reminded once each time it goes idle: `Cart.reminded_at` is set when the email is
queued, and touching the cart again starts a new idle period. There is no weekly limit per
customer: someone who shops two or three times a week gets a reminder for each cart they leave.
A cart whose owner cannot be mailed (suppressed address, choice withdrawn) is still marked, so it
does not use up the batch again; only emails actually queued are counted. A cart that is reminded late (the sweep was down) is still reminded, within a short grace period.
"""

from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import CART_REMINDER_LATE_HOURS, cart_reminder_hours, frontend_base_url
from domains.customers.models import Customer
from domains.orders import repository
from domains.orders.models import Cart
from domains.orders.service import cart_view
from shared.money import format_money

BATCH = 100
SHOWN = 3


async def _lines(db: AsyncSession, cart: Cart, customer: Customer) -> tuple[list[dict], int, str]:
    """(lines to show, how many more, subtotal text) for what can be bought, in the customer's
    currency; USD if their own has no rate. Empty when nothing can be bought."""
    for currency in dict.fromkeys((customer.preferred_currency, "USD")):
        view = await cart_view(db, cart, currency)
        buyable = [i for i in view.items if i.available and i.line_total_minor is not None]
        if buyable:
            lines = [
                {
                    "title": i.title,
                    "qty": i.quantity,
                    "line_total": format_money(i.line_total_minor or 0, currency),
                }
                for i in buyable[:SHOWN]
            ]
            return lines, len(buyable) - len(lines), format_money(view.subtotal_minor, currency)
    return [], 0, ""


async def run(db: AsyncSession, now: datetime, limit: int = BATCH) -> dict:
    """Queue the reminder for each cart that is due. Safe to run twice."""
    from workers import dispatch

    idle_before = now - timedelta(hours=cart_reminder_hours())
    not_before = idle_before - timedelta(hours=CART_REMINDER_LATE_HOURS)
    prepared = []
    for cart, customer in await repository.carts_due_reminder(db, idle_before, not_before, limit):
        lines, more, subtotal = await _lines(db, cart, customer)
        if lines:  # nothing left to buy: nothing to remind about
            prepared.append((cart.id, cart.updated_at, customer, lines, more, subtotal))
    sent = 0
    # Pricing is done; the rest is quick, so the rows are held only briefly.
    for cart_id, seen, customer, lines, more, subtotal in prepared:
        if not await repository.claim_cart_reminder(db, cart_id, seen, now):
            continue
        queued = await dispatch.enqueue_cart_reminder(
            db,
            dedupe=f"cart_reminder:{cart_id}:{int(seen.timestamp())}",
            customer_id=customer.id,
            to_email=customer.email,
            to_name=customer.first_name or "there",
            context={
                "lines": lines,
                "more": more,
                "subtotal": subtotal,
                "link": f"{frontend_base_url()}/cart",
            },
        )
        if queued:
            sent += 1
    return {"cart_reminders": sent}
