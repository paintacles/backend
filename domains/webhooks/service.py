"""Webhook ingestion: shared-secret gate, dedupe, fetch-and-confirm, dispatch.

Every inbound body lands in processed_events exactly once (unique provider
+ event_id). Application order: parse → dedupe → confirm against the
provider API → dispatch. Confirmation failure quarantines (202 recorded,
nothing applied) instead of failing loudly — providers retry webhooks, and
a 500 loop helps nobody.
"""

import hashlib
import hmac
import os
from uuid import UUID

import httpx2
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from domains.fulfillment import service as fulfillment_service
from domains.orders import service as orders_service
from domains.webhooks import repository
from domains.webhooks.errors import BadSharedSecretError, ClaimNotFoundError, UnknownProviderError
from domains.webhooks.models import ClaimStatus, ProviderClaim
from shared.providers import ProviderError, ProviderNotFound, ProviderWebhookEvent

_PROVIDERS = ("printful", "printify", "test")


def check_shared_secret(provided: str | None) -> None:
    expected = os.getenv("WEBHOOK_SHARED_SECRET", "")
    if not expected:
        return  # unset: gate open, logged at startup by the route layer note
    if not provided or not hmac.compare_digest(provided, expected):
        raise BadSharedSecretError()


def check_printify_signature(raw_body: bytes, signature: str | None) -> None:
    """Verify `X-Pfy-Signature: sha256={hmac_hex(body, secret)}`.

    Open gate when PRINTIFY_WEBHOOK_SECRET is unset (dev/test); enforce
    with constant-time compare otherwise. Never log the secret.
    """
    from domains.fulfillment.adapters.printify import PrintifyAdapter

    secret = os.getenv("PRINTIFY_WEBHOOK_SECRET", "")
    if not secret:
        return
    if not PrintifyAdapter.verify_signature(raw_body, signature, secret):
        raise BadSharedSecretError()


async def ingest(db: AsyncSession, provider: str, body: dict, actor: str) -> tuple[bool, str]:
    """Returns (applied, note). Never raises on provider-shaped problems."""
    if provider not in _PROVIDERS:
        raise UnknownProviderError(provider)
    from domains.fulfillment.adapters import registry

    adapter = registry.get(provider)
    event = adapter.parse_webhook(body)
    if event is None:
        await repository.record(
            db, provider, _fallback_id(body), applied=False, note="unrecognized shape"
        )
        return False, "unrecognized shape recorded"

    seen = await repository.get_event(db, provider, event.event_id)
    if seen is not None:
        return False, "duplicate acknowledged"

    # Fetch-and-confirm: the event must describe an order the provider knows.
    confirmed_id: str | None = None
    if event.provider_order_id is not None:
        try:
            live = await adapter.get_order(provider_order_id=event.provider_order_id)
            if live.provider_order_id == event.provider_order_id:
                confirmed_id = live.provider_order_id
        except ProviderNotFound, ProviderError, httpx2.HTTPError:
            confirmed_id = None
    if event.provider_order_id is not None and confirmed_id is None:
        await repository.record(
            db, provider, event.event_id, applied=False, note="unconfirmed quarantined", raw=body
        )
        return False, "unconfirmed quarantined"

    await repository.record(db, provider, event.event_id, applied=True, raw=body)
    await _dispatch(db, provider, event, actor)
    return True, "applied"


def _fallback_id(body: dict) -> str:
    digest = hashlib.sha256(str(sorted(body.items())).encode()).hexdigest()[:32]
    return f"unknown:{digest}"


async def _dispatch(db: AsyncSession, provider: str, event: ProviderWebhookEvent, actor: str) -> None:
    etype = event.event_type
    if etype.startswith("product:"):
        await _dispatch_product_event(db, provider, event, actor)
        return
    if event.provider_order_id is None:
        return
    if "refund" in etype:
        fulfillment = await fulfillment_service.get_by_provider_id_safe(
            db, provider, event.provider_order_id
        )
        if fulfillment is not None:
            await orders_service.record_adjustment(
                db,
                fulfillment.order_id,
                actor,
                {"provider_refund_event": etype, "raw_status": event.status_raw},
            )
        return
    await fulfillment_service.apply_update(
        db,
        provider,
        event.provider_order_id,
        event.status_raw or "",
        tracking_number=event.tracking_number,
        tracking_url=event.tracking_url,
        carrier=event.carrier,
        raw=event.raw,
        actor=actor,
    )


async def _dispatch_product_event(
    db: AsyncSession, provider: str, event: ProviderWebhookEvent, actor: str
) -> None:
    """Printify product events: `publish:succeeded` enqueues a content
    refresh (cheap when unchanged — hash short-circuits); other topics
    record-only (ingest already stored the event row)."""
    from domains.catalog import printify_sync
    from domains.ops import service as ops_service

    _ = actor
    if provider != "printify" or event.event_type != "product:publish:succeeded":
        return
    raw = event.raw if isinstance(event.raw, dict) else {}
    pid = raw.get("_printify_product_id")
    if not pid:
        return
    product = await printify_sync.find_local_product(db, str(pid))
    if product is None:
        return  # not imported — nothing to refresh
    await ops_service.enqueue(
        db,
        "sync.printify_refresh",
        {"product_id": str(product.id)},
        dedupe_key=f"printify-refresh:{pid}",
    )


async def update_claim(
    db: AsyncSession, claim_id: UUID, status_raw: str, actor: str
) -> ProviderClaim:
    result = await db.execute(select(ProviderClaim).where(ProviderClaim.id == claim_id))
    claim = result.scalar_one_or_none()
    if claim is None:
        raise ClaimNotFoundError(claim_id)
    try:
        status = ClaimStatus(status_raw)
    except ValueError as exc:
        raise ValueError(f"unknown claim status: {status_raw}") from exc
    if claim.status != ClaimStatus.OPENED:
        raise ValueError(f"claim already {claim.status.value}")
    claim.status = status
    await repository.save(db, claim)
    await orders_service.record_adjustment(
        db, claim.order_id, actor, {"claim": str(claim.id), "status": status.value}
    )
    return claim


async def list_claims(
    db: AsyncSession, page: int, page_size: int
) -> tuple[list[ProviderClaim], int]:
    return await repository.list_claims(db, page_size, (page - 1) * page_size)
