"""Retirement of event products.

An event product is made for one buyer and carries that buyer's design. Seven days
(BULK_RETIRE_AFTER_DAYS) after the order is fulfilled or cancelled it is deleted here and at the
print provider, and the design file addresses stored for the order's lines are cleared, so what
the storefront tells customers (custom designs are not kept) is true. The order itself stays:
titles, SKUs, quantities and prices are the record of what was bought, and never hold a design.
"""

from datetime import datetime, timedelta

from core.config import bulk_retire_after_days
from domains.orders.models import Order, OrderEventKind

_END_EVENTS = (OrderEventKind.FULFILLED, OrderEventKind.CANCELLED)


def settled_at(order: Order) -> datetime | None:
    """When the order reached its end: the first FULFILLED event (as the rewards walk does) or
    its CANCELLED event. None while it is still in progress. `order.events` must be loaded."""
    times = [e.created_at for e in order.events if e.kind in _END_EVENTS]
    return min(times) if times else None


def retire_on(order: Order) -> datetime | None:
    """When the order's event product is due to be deleted, or None until it is settled."""
    ended = settled_at(order)
    return None if ended is None else ended + timedelta(days=bulk_retire_after_days())
