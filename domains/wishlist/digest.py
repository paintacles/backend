"""The weekly "back in stock" email for saved items.

A customer is told once about each restock, in one message: up to `wishlist_digest_max_items()`
items with tiny pictures, and a "see all" link when there are more. The sweep runs hourly through
a Saturday window so a large audience is spread over hours instead of arriving in one burst.

Every waiting item of an emailed customer is marked notified, including ones that went out of
stock again before the email was built and ones the customer's preferences stopped: an item is
only ever offered again by a new restock, never by the sweep running twice.
"""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import frontend_base_url, wishlist_digest_batch, wishlist_digest_max_items
from domains.catalog.image_service import thumbnail_url
from domains.customers.models import Customer
from domains.wishlist import repository
from domains.wishlist.service import availability_of, image_for, options_of

SATURDAY = 5
WINDOW_HOURS = range(10, 16)  # 10:00 to 15:59 UTC


def in_window(now: datetime) -> bool:
    return now.weekday() == SATURDAY and now.hour in WINDOW_HOURS


def _options_text(options: dict[str, str]) -> str:
    return ", ".join(f"{name}: {value}" for name, value in options.items())


async def build_digest(db: AsyncSession, customer: Customer) -> tuple[list[dict], int, list]:
    """(lines to show, how many more, ids of every waiting item). Items that cannot be bought
    right now are left out of the lines but still returned in the ids."""
    waiting = await repository.waiting_items(db, customer.id)
    item_ids = [item.id for item, _, _ in waiting]
    buyable = [(v, p) for _, v, p in waiting if availability_of(v, p)[0] == "available"]
    images = await repository.images_for(db, list({p.id for _, p in buyable}))
    base = frontend_base_url()
    shown = []
    for variant, product in buyable[: wishlist_digest_max_items()]:
        image = image_for(variant, images.get(product.id, []))
        shown.append(
            {
                "title": product.title,
                "options": _options_text(options_of(variant)),
                "image_url": thumbnail_url(
                    image.renditions if image else None, image.url if image else None
                ),
                "link": f"{base}/account/wishlist?variant={variant.id}",
            }
        )
    return shown, max(len(buyable) - len(shown), 0), item_ids


async def run(db: AsyncSession, now: datetime, limit: int | None = None) -> dict:
    """Queue this hour's digests. Outside the Saturday window it does nothing, so an hourly
    mirror can call it every hour of the week. Safe to run twice."""
    from workers import dispatch

    if not in_window(now):
        return {"wishlist_digests": 0, "skipped": "not_digest_window"}
    iso = now.isocalendar()
    sent = 0
    for customer in await repository.customers_waiting(db, limit or wishlist_digest_batch()):
        lines, more, item_ids = await build_digest(db, customer)
        if lines and await dispatch.enqueue_wishlist_digest(
            db,
            dedupe=f"wishlist-digest:{customer.id}:{iso.year}-W{iso.week:02d}",
            customer_id=customer.id,
            to_email=customer.email,
            to_name=customer.first_name or "there",
            context={
                "lines": lines,
                "more_count": more,
                "link": f"{frontend_base_url()}/account/wishlist",
            },
        ):
            sent += 1
        await repository.mark_notified(db, item_ids, now)
    return {"wishlist_digests": sent}
