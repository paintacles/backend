"""Internal ops routes (not versioned API): route-mode task pull."""

import os

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.rate_limit import limit
from workers.runner import run_pulled

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post("/tasks/pull", response_model=dict)
@limit("default")
async def pull_tasks(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """External cron hits this in serverless mode. Secret-guarded; claims
    due outbox rows and executes them inline."""
    _ = request
    _require_pull_secret(x_task_secret)
    return await run_pulled(db, worker_id="route-pull", limit=10)


def _require_pull_secret(provided: str | None) -> None:
    expected = os.getenv("TASK_PULL_SECRET", "")
    if not expected:
        raise AppError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "pull_unconfigured",
            "TASK_PULL_SECRET is not set",
        )
    import hmac

    if not provided or not hmac.compare_digest(provided, expected):
        raise AppError(status.HTTP_401_UNAUTHORIZED, "bad_task_secret", "Bad task secret")


@router.post("/sync/reconcile-fulfillments", response_model=dict)
@limit("default")
async def pull_reconcile(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the hourly worker cron. Hit on an hourly
    external cron; executes the shared sweep inline."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_reconcile_fulfillments

    return await run_reconcile_fulfillments(db)


@router.post("/sync/printify-availability", response_model=dict)
@limit("default")
async def pull_printify_availability(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the */15 worker cron. Hit on a 15-min external
    cron; executes the shared sweep inline."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_printify_availability_sweep

    return await run_printify_availability_sweep(db)


@router.post("/sync/reconcile-payments", response_model=dict)
@limit("default")
async def pull_reconcile_payments(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the */10 worker cron. Hit on a 10-min external
    cron; executes the identical sweep inline (get_db commits on success)."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_reconcile_payments

    return await run_reconcile_payments(db)


@router.post("/sync/printify-shipping", response_model=dict)
@limit("default")
async def pull_printify_shipping(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the daily worker cron: refresh the saved Printify shipping rates."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_printify_shipping_sync

    return await run_printify_shipping_sync(db)


@router.post("/sync/release-held-orders", response_model=dict)
@limit("default")
async def pull_release_held_orders(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the */15 backstop: release any held order whose time has come.
    The per-order release rides /internal/tasks/pull, which must run at least once a minute."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_release_held_orders

    return await run_release_held_orders(db)


@router.post("/sync/purge-outbox", response_model=dict)
@limit("default")
async def pull_purge_outbox(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the daily purge of finished outbox rows."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_purge_outbox

    return await run_purge_outbox(db)


@router.post("/sync/recommendations", response_model=dict)
@limit("default")
async def pull_recommendations(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the twice-hourly recommendations refresh (hit it on a 30-minute
    external cron)."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_recommendations_refresh

    return await run_recommendations_refresh(db)


@router.post("/sync/notify-health", response_model=dict)
@limit("default")
async def pull_notify_health(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the hourly email failure check."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_notify_health

    return await run_notify_health(db)


@router.post("/sync/image-renditions", response_model=dict)
@limit("default")
async def pull_image_renditions(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the */10 backstop: resize one batch of pending product images."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_image_renditions

    return await run_image_renditions(db)


@router.post("/sync/abandon-carts", response_model=dict)
@limit("default")
async def pull_abandon_carts(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the daily sweep that marks long-untouched carts abandoned."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_abandon_carts

    return await run_abandon_carts(db)


@router.post("/sync/retire-event-products", response_model=dict)
@limit("default")
async def pull_retire_event_products(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the daily sweep that deletes event products and their design file
    addresses a set number of days after their order is fulfilled or cancelled."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_retire_event_products

    return await run_retire_event_products(db)


@router.post("/sync/bulk-payment-reminders", response_model=dict)
@limit("default")
async def pull_bulk_payment_reminders(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the daily sweep that reminds buyers of unpaid admin-created orders."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_bulk_payment_reminders

    return await run_bulk_payment_reminders(db)


@router.post("/sync/expire-promotions", response_model=dict)
@limit("default")
async def pull_expire_promotions(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the daily sweep that marks ended promotions and coupons expired."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_expire_promotions

    return await run_expire_promotions(db)


@router.post("/sync/cart-reminders", response_model=dict)
@limit("default")
async def pull_cart_reminders(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the half-hourly sweep that queues the cart reminder emails."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_cart_reminders

    return await run_cart_reminders(db)


@router.post("/sync/review-requests", response_model=dict)
@limit("default")
async def pull_review_requests(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the daily sweep that queues the review request and reminder emails."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_review_requests

    return await run_review_requests(db)


@router.post("/sync/review-aggregates", response_model=dict)
@limit("default")
async def pull_review_aggregates(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the nightly check that repairs drifted product rating counters."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_review_aggregates

    return await run_review_aggregates(db)


@router.post("/sync/prune-visits", response_model=dict)
@limit("default")
async def pull_prune_visits(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the daily deletion of anonymous visit tallies past 26 months."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_prune_visits

    return await run_prune_visits(db)


@router.post("/sync/wishlist-digest", response_model=dict)
@limit("default")
async def pull_wishlist_digest(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the hourly Saturday sweep that queues the wishlist digest emails.
    Call it every hour; outside the Saturday window it does nothing."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_wishlist_digest

    return await run_wishlist_digest(db)


@router.post("/sync/promotion-rewards", response_model=dict)
@limit("default")
async def pull_promotion_rewards(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_task_secret: str | None = Header(None, alias="X-Task-Secret"),
) -> dict:
    """Serverless mirror of the quarter-hourly sweep for loyalty coupons, hidden finds,
    promotion announcements and reminders."""
    _ = request
    _require_pull_secret(x_task_secret)
    from workers.tasks.sync import run_promotion_rewards

    return await run_promotion_rewards(db)
