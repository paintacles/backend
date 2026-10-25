"""Webhook ingestion: HMAC gate, dedupe, fetch-and-confirm, dispatch.

Every inbound body lands in processed_events exactly once (unique provider
+ event_id). Application order: parse → dedupe → confirm against the
provider API → dispatch. Confirmation failure quarantines (202 recorded,
nothing applied) instead of failing loudly — providers retry webhooks, and
a 500 loop helps nobody.
"""

import base64
import hashlib
import hmac
import logging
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

log = logging.getLogger("paintacles.webhooks")

_PROVIDERS = ("printful", "printify", "test")


def check_printify_signature(raw_body: bytes, signature: str | None) -> None:
    """Verify `X-Pfy-Signature: sha256={hmac_hex(body, secret)}`.

    Open gate when PRINTIFY_WEBHOOK_SECRET is unset outside production (dev/test; the boot
    check warns). In production an unset secret fails closed: the app does not boot without
    it, and this refuses every delivery should it ever be missing at runtime. Enforce with
    constant-time compare otherwise. Never log the secret.
    """
    from core.config import ConfigError, is_production
    from domains.fulfillment.adapters.printify import PrintifyAdapter

    secret = os.getenv("PRINTIFY_WEBHOOK_SECRET", "")
    if not secret:
        if is_production():
            raise ConfigError("PRINTIFY_WEBHOOK_SECRET is not set")
        return
    if not PrintifyAdapter.verify_signature(raw_body, signature, secret):
        raise BadSharedSecretError()


def _check_path_token(env_name: str, configured: str, token: str | None) -> None:
    """The shared-secret-in-the-URL gate: the endpoint is `/webhooks/<provider>/<secret>`.

    A path segment, never the query string: query strings are what proxies, analytics and error
    trackers habitually record. The variable may hold several comma separated values so a
    rotation can overlap (add the new one, repoint the provider, drop the old one).

    Open when the secret is unset outside production (the boot check warns), a refusal in
    production. Constant-time compare against every value; the secret is never logged
    (core.logging redacts the path)."""
    from core.config import ConfigError, is_production

    secrets = [v.strip() for v in configured.split(",") if v.strip()]
    if not secrets:
        if is_production():
            raise ConfigError(f"{env_name} is not set")
        return
    given = (token or "").encode()
    matched = False
    for secret in secrets:  # no early exit: timing does not reveal which entry matched
        matched |= hmac.compare_digest(given, secret.encode())
    if not matched:
        raise BadSharedSecretError()


def check_printful_token(token: str | None) -> None:
    """Printful signs nothing and cannot send headers, so the endpoint URL carries the shared
    secret as its last path segment: `/webhooks/printful/<PRINTFUL_WEBHOOK_SECRET>`."""
    _check_path_token("PRINTFUL_WEBHOOK_SECRET", os.getenv("PRINTFUL_WEBHOOK_SECRET", ""), token)


def check_brevo_token(token: str | None) -> None:
    """Brevo's webhook has no signature scheme we can rely on, so the URL carries the secret:
    `/webhooks/brevo/<BREVO_WEBHOOK_SECRET>`."""
    _check_path_token("BREVO_WEBHOOK_SECRET", os.getenv("BREVO_WEBHOOK_SECRET", ""), token)


def check_flutterwave_signature(raw_body: bytes, signature: str | None) -> None:
    """Verify `flutterwave-signature: base64(HMAC-SHA256(raw body, webhook secret))`.

    Fails closed: with no configured secret this raises ConfigError (a
    RuntimeError the router maps to 503) rather than accepting anything.
    Constant-time compare; the secret is never logged.
    """
    from core.config import load_flutterwave_settings

    secret = load_flutterwave_settings().webhook_secret
    expected = base64.b64encode(hmac.new(secret.encode(), raw_body, hashlib.sha256).digest())
    if not signature or not hmac.compare_digest(expected, signature.encode()):
        raise BadSharedSecretError()


FLUTTERWAVE_ACTOR = "provider:flutterwave"


async def ingest_flutterwave(db: AsyncSession, body: dict) -> tuple[bool, str]:
    """Flutterwave payment events: dedupe, then resolve against the provider.

    Payload fields are only used to LOCATE our records; truth comes from a
    provider read inside payments.apply_*_event. A provider read failure
    propagates (the router answers non-200 so Flutterwave retries, and the
    whole transaction, including the dedupe row, rolls back so the retry is
    processed, not deduped). Mirrors the printify path: record, then apply.
    """
    from domains.payments import service as payments_service

    event_id = body.get("webhook_id") or body.get("id")  # docs use both spellings
    etype = body.get("type")
    data = body.get("data")
    if not isinstance(event_id, str) or not isinstance(etype, str) or not isinstance(data, dict):
        await repository.record(
            db,
            "flutterwave",
            _fallback_id(body),
            applied=False,
            note="unrecognized shape",
        )
        return False, "unrecognized shape recorded"
    if await repository.get_event(db, "flutterwave", event_id) is not None:
        return False, "duplicate acknowledged"

    payment = None
    note = "applied"
    if etype == "charge.completed":
        reference = data.get("reference")
        charge_id = data.get("id")
        payment = await payments_service.apply_charge_event(
            db,
            provider_ref=charge_id if isinstance(charge_id, str) else None,
            reference=reference if isinstance(reference, str) else None,
            actor=FLUTTERWAVE_ACTOR,
            single_attempt=True,  # 60s webhook budget; Flutterwave and the sweep retry
        )
        if payment is None:
            note = "unknown charge; sweep will reconcile"
    elif etype == "refund.completed":
        refund_id = data.get("id")
        if isinstance(refund_id, str):
            payment = await payments_service.apply_refund_event(
                db, provider_ref=refund_id, actor=FLUTTERWAVE_ACTOR, single_attempt=True
            )
        if payment is None:
            note = "unknown refund; sweep will reconcile"
    else:
        note = f"ignored event type {etype[:60]}"
    applied = payment is not None
    if (
        await repository.record(
            db, "flutterwave", event_id, applied=applied, note=None if applied else note, raw=body
        )
        is None
    ):
        return False, "duplicate acknowledged"  # a redelivery recorded it first
    return applied, note


async def ingest_brevo(db: AsyncSession, body: dict) -> tuple[bool, str]:
    """One Brevo transactional event (delivered, hard_bounce, spam, ...).

    The sender's body only LOCATES our records (message id) and names the address to stop
    writing to; it changes nothing but the ledger row and the suppression list, and every
    change is idempotent, so a replay is harmless. The dedupe row keeps what we saw without
    the recipient or the subject: the raw copy holds only the event and the message id."""
    from domains.notify import service as notify_service

    event = body.get("event")
    message_id = body.get("message-id") or body.get("messageId")
    email = body.get("email")
    if not isinstance(event, str) or not event.strip():
        await repository.record(
            db, "brevo", _fallback_id(body), applied=False, note="unrecognized shape"
        )
        return False, "unrecognized shape recorded"
    ref = message_id.strip() if isinstance(message_id, str) and message_id.strip() else None
    event_id = f"{ref or _fallback_id(body)}:{event.strip().lower()}"[:512]
    if await repository.get_event(db, "brevo", event_id) is not None:
        return False, "duplicate acknowledged"
    outcome = await notify_service.record_provider_event(
        db,
        event=event,
        provider_ref=ref,
        email=email if isinstance(email, str) and "@" in email else None,
    )
    # Not the "reason" text: a bounce reason often quotes the recipient's address.
    kept = {"event": event.strip().lower()[:32], "message_id": ref}
    applied = outcome != "ignored"
    if (
        await repository.record(
            db, "brevo", event_id, applied=applied, note=None if applied else outcome, raw=kept
        )
        is None
    ):
        return False, "duplicate acknowledged"  # a redelivery recorded it first
    return applied, outcome


async def ingest(db: AsyncSession, provider: str, body: dict, actor: str) -> tuple[bool, str]:
    """Returns (applied, note). Never raises on provider-shaped problems."""
    from core.config import is_production

    # The test adapter is a dev/test fixture: in production it does not exist.
    if provider not in _PROVIDERS or (provider == "test" and is_production()):
        raise UnknownProviderError(provider)
    from domains.fulfillment.adapters import registry

    adapter = registry.get(provider)
    event = adapter.parse_webhook(body)
    if event is None:
        fallback = _fallback_id(body)
        if await repository.get_event(db, provider, fallback) is not None:
            return False, "duplicate acknowledged"  # a redelivery must not trip the unique key
        await repository.record(db, provider, fallback, applied=False, note="unrecognized shape")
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
        if (
            await repository.record(
                db,
                provider,
                event.event_id,
                applied=False,
                note="unconfirmed quarantined",
                raw=body,
            )
            is None
        ):
            return False, "duplicate acknowledged"
        return False, "unconfirmed quarantined"

    if await repository.record(db, provider, event.event_id, applied=True, raw=body) is None:
        # Another delivery of this event got here first (it was still in flight when the
        # duplicate check ran); it does the work, this one only acknowledges.
        return False, "duplicate acknowledged"
    await _dispatch(db, provider, event, actor)
    return True, "applied"


def _fallback_id(body: dict) -> str:
    digest = hashlib.sha256(str(sorted(body.items())).encode()).hexdigest()[:32]
    return f"unknown:{digest}"


async def _dispatch(
    db: AsyncSession, provider: str, event: ProviderWebhookEvent, actor: str
) -> None:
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
    """Printify product events.

    `product:publish:started` queues the channel handshake (`queue_publish_handshake`)
    and the webhook answers at once: for an API-linked shop Printify locks the listing
    until the channel mirrors it and reports the outcome, and mirroring a new product
    can take longer than Printify waits for a webhook answer before redelivering.

    `product:publish:succeeded` and `product:updated` enqueue a content refresh (cheap
    when unchanged — hash short-circuits). `product:updated` is what Printify sends for
    edits to an already-published product, so it is the one that makes a changed mockup
    or default variant reach the storefront. Every other topic is record-only (ingest
    already stored the event row).
    """
    _ = actor
    if provider != "printify":
        return  # today only Printify sends product topics
    raw = event.raw if isinstance(event.raw, dict) else {}
    pid = raw.get("_printify_product_id")
    if event.event_type == "product:publish:started":
        await queue_publish_handshake(db, pid)
        return
    if event.event_type in {"product:publish:succeeded", "product:updated"} and pid:
        from domains.catalog import printify_sync
        from domains.ops import service as ops_service

        product = await printify_sync.find_local_product(db, str(pid))
        if product is None:
            return  # not imported — nothing to refresh
        await ops_service.enqueue(
            db,
            "sync.printify_refresh",
            {"product_id": str(product.id)},
            dedupe_key=f"printify-refresh:{pid}:{event.event_id}"[:512],
        )


PUBLISH_TASK = "sync.printify_publish"


async def queue_publish_handshake(db: AsyncSession, pid: object) -> None:
    """Queue the publish handshake for the task runner (`/internal/tasks/pull`, or the
    worker relay). The webhook must answer fast: an 83-second import of a new product
    ran past Printify's wait, and the redelivery that followed collided with it. One
    queued row per product however many deliveries arrive; Printify keeps the listing
    locked until the task reports the outcome, usually within a minute."""
    from domains.ops import service as ops_service

    if not pid:
        await ops_service.record_warning(
            db,
            kind="publish_handshake",
            source="printify webhook",
            message="product:publish:started without a product id: nothing to confirm",
        )
        return
    await ops_service.enqueue_once(
        db,
        PUBLISH_TASK,
        {"printify_product_id": str(pid)},
        dedupe_key=f"printify-publish:{pid}",
    )


async def close_publish_handshake(db: AsyncSession, pid: object) -> None:
    """Run the publish handshake so that no local failure leaves the listing locked.

    Runs in the background task queued by `queue_publish_handshake`. The product stays
    locked in Printify until the channel reports an outcome, so an error of ours must
    still answer it. Provider and network failures propagate (nothing was decided; the
    task tries again later). Anything else is a bug or a bad local state: it is logged
    with its traceback, its partial writes are rolled back to the savepoint, and the
    publish is refused to Printify with a reason so the lock clears and an admin sees a
    warning.
    """
    from domains.fulfillment.adapters import registry
    from domains.ops import service as ops_service

    adapter = registry.get("printify")  # unconfigured → RuntimeError → the task dead-letters
    try:
        async with db.begin_nested():
            await _run_publish_handshake(db, pid)
    except ProviderError, httpx2.HTTPError:
        raise  # nothing was decided: the task tries again later
    except Exception as exc:  # the lock must clear whatever broke
        log.exception("publish handshake failed for printify product %s", pid)
        reason = f"channel error: {type(exc).__name__}"
        if pid:
            await adapter.confirm_publish_failed(printify_product_id=str(pid), reason=reason)
        await ops_service.record_warning(
            db,
            kind="publish_handshake",
            source="printify webhook",
            message="publish refused as failed: the handshake raised an unexpected error",
            details={"printify_product_id": str(pid) if pid else None, "error": reason},
        )


async def _run_publish_handshake(db: AsyncSession, pid: object) -> None:
    """Report a publish request's outcome to Printify.

    The channel contract: publishing locks the listing and waits for this channel to
    mirror the product into the storefront and confirm the outcome. A product we do
    not have yet is imported on the spot (content + availability + artwork, the same
    pass the admin import runs); a known product is content-refreshed first, so the
    listing decision is made against the dashboard's current state. The activation
    goes through the catalog's own transition (sellability gates included) so
    publishing can never list a product whose customers' orders we could not fulfil.
    """
    from domains.catalog import printify_sync
    from domains.catalog.errors import IllegalStatusTransitionError, ProductNotSellableError
    from domains.catalog.models import ProductStatus
    from domains.fulfillment.adapters import registry
    from domains.ops import service as ops_service

    if not pid:
        await ops_service.record_warning(
            db,
            kind="publish_handshake",
            source="printify webhook",
            message="product:publish:started without a product id: nothing to confirm",
        )
        return
    adapter = registry.get("printify")  # unconfigured → RuntimeError → router 503 → redelivery
    from domains.admin import service as admin_service
    from domains.catalog.errors import (
        ProductNotFoundError,
        ProviderPayloadError,
        SkuConflictError,
    )

    product = await printify_sync.find_local_product(db, str(pid))
    if product is None:
        # The handshake is the mirror step (per Printify's channel contract): publishing
        # means list this product, so the channel imports it now instead of refusing
        # until an operator imports by hand. Content + availability + artwork in one
        # pass (artwork failures are best-effort; readiness then refuses with a truthful
        # reason). Sku/payload rejections unlock the listing as failed.
        try:
            product, _report = await admin_service.printify_import(
                db,
                str(pid),
                "publish handshake",
                True,
                actor="webhook:printify",
                mirror_images=False,  # mockups stay referenced; mirroring is a sweep concern
            )
        except (ProviderPayloadError, SkuConflictError, ProductNotFoundError) as exc:
            await adapter.confirm_publish_failed(
                printify_product_id=str(pid), reason=f"import rejected: {exc}"
            )
            await ops_service.record_warning(
                db,
                kind="publish_handshake",
                source="printify webhook",
                message="publish could not import the product",
                details={"printify_product_id": str(pid), "error": str(exc)},
            )
            return
    else:
        # Publish lists the product as the dashboard holds it NOW: bring the local
        # mirror current first — the hash short-circuits unchanged content, and the
        # refresh also repairs store-side state a pre-wiring import left behind
        # (stale provider refs, maps without print files). Activation is then judged
        # against fresh content, never the difference between two syncs.
        try:
            product, _report = await admin_service.printify_refresh(
                db,
                product.id,
                "publish handshake",
                True,
                actor="webhook:printify",
                mirror_images=False,  # mockup mirroring stays a sweep concern
            )
        except (ProviderPayloadError, ProductNotFoundError, SkuConflictError) as exc:
            await adapter.confirm_publish_failed(
                printify_product_id=str(pid), reason=f"refresh rejected: {exc}"
            )
            await ops_service.record_warning(
                db,
                kind="publish_handshake",
                source="printify webhook",
                message="publish could not refresh the product",
                details={"printify_product_id": str(pid), "error": str(exc)},
            )
            return
    details = {"printify_product_id": str(pid)}
    if product.status != ProductStatus.ACTIVE:
        from domains.catalog import service as catalog_service

        try:
            await catalog_service.transition(db, product.id, ProductStatus.ACTIVE)
        except ProductNotSellableError as exc:
            await adapter.confirm_publish_failed(
                printify_product_id=str(pid),
                reason="not sellable: " + "; ".join(exc.reasons),
            )
            await ops_service.record_warning(
                db,
                kind="publish_handshake",
                source="printify webhook",
                message="publish refused as failed: the product is not sellable locally",
                product_id=product.id,
                product_title=product.title,
                details={**details, "reasons": exc.reasons},
            )
            return
        except IllegalStatusTransitionError:
            await adapter.confirm_publish_failed(
                printify_product_id=str(pid),
                reason="archived locally: republishing needs a local reactivation first",
            )
            await ops_service.record_warning(
                db,
                kind="publish_handshake",
                source="printify webhook",
                message="publish refused as failed: the local product is archived",
                product_id=product.id,
                product_title=product.title,
                details=details,
            )
            return
    await adapter.confirm_publish_succeeded(
        printify_product_id=str(pid),
        external={"id": str(product.id), "handle": str(product.uid)},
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
