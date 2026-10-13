"""Printful adapter. Docs: https://developers.printful.com/docs/

Auth: `Authorization: Bearer <token>` (+ `X-PF-Store-Id` for account-level
tokens). Envelope: every response is {code, result}. Idempotency: pass our
order id as `external_id` — retried creates cannot duplicate. Rate limit:
120/min; 429 carries Retry-After (handled in adapters/http.py).

Order statuses (pinned from docs): draft, pending, failed, canceled,
inprocess, onhold, partial, archived. Shipments carry tracking_number /
tracking_url / carrier. Delivery is carrier-side — Printful never reports
it, so `delivered` only ever comes from explicit tracking confirmation.
"""

import httpx2

from domains.fulfillment.adapters.http import request as call
from shared.providers import (
    CreateOrder,
    ProviderNotFound,
    ProviderOrder,
    ProviderWebhookEvent,
)

BASE_URL = "https://api.printful.com"

# Raw status → our fulfillment state. Anything absent → None (no transition,
# raw retained). `failed` maps to None too: a failed create is not a state,
# it is a dead-letter with the raw payload attached.
STATUS_MAP: dict[str, str] = {
    "draft": "created",
    "pending": "routed",
    "inprocess": "routed",
    "onhold": "routed",
    "partial": "routed",
    "canceled": "cancelled",
}

# Webhook event types we act on (docs: Webhook API). Anything else parses
# to None — recorded, never applied.
TRACKING_EVENTS = {"package_shipped"}
REFUND_EVENTS = {"order_refunded"}
CANCEL_EVENTS = {"order_canceled"}
FAILURE_EVENTS = {"order_failed"}


class PrintfulAdapter:
    name = "printful"

    def __init__(self, token: str, store_id: str | None = None) -> None:
        headers = {"Authorization": f"Bearer {token}"}
        if store_id:
            headers["X-PF-Store-Id"] = store_id
        self._client = httpx2.AsyncClient(base_url=BASE_URL, headers=headers)

    @staticmethod
    def _unwrap(body: dict) -> dict:
        result = body.get("result", body)
        if not isinstance(result, dict):
            raise ProviderNotFound(f"unexpected Printful shape: {str(body)[:200]}")
        return result

    @staticmethod
    def _shipments(data: dict) -> list[dict]:
        shipments = data.get("shipments", [])
        return shipments if isinstance(shipments, list) else []

    def _to_order(self, data: dict) -> ProviderOrder:
        shipments = self._shipments(data)
        first = shipments[0] if shipments else {}
        return ProviderOrder(
            provider_order_id=str(data.get("id")),
            status_raw=str(data.get("status", "unknown")),
            tracking_number=first.get("tracking_number"),
            tracking_url=first.get("tracking_url"),
            carrier=first.get("carrier"),
            raw=data,
        )

    async def create_order(self, payload: CreateOrder) -> ProviderOrder:
        body = {
            "external_id": payload.external_id,
            "confirm": True,
            "recipient": {
                "name": payload.recipient.name,
                "address1": payload.recipient.address1,
                "address2": payload.recipient.address2,
                "city": payload.recipient.city,
                "state_code": payload.recipient.province,
                "zip": payload.recipient.postal_code,
                "country_code": payload.recipient.country,
                "phone": payload.recipient.phone,
                "email": payload.recipient.email,
            },
            "items": [
                {
                    "variant_id": int(line.provider_variant_id),
                    "quantity": line.quantity,
                    "files": [{"url": url} for url in line.files],
                    "external_id": f"{payload.external_id}:{line.sku}",
                }
                for line in payload.lines
            ],
        }
        response = await call(self._client, "POST", "/orders", json=body)
        return self._to_order(self._unwrap(response.json()))

    async def cancel_order(self, *, provider_order_id: str) -> ProviderOrder:
        response = await call(self._client, "DELETE", f"/orders/{provider_order_id}")
        return self._to_order(self._unwrap(response.json()))

    async def get_order(self, *, provider_order_id: str) -> ProviderOrder:
        response = await call(self._client, "GET", f"/orders/{provider_order_id}")
        return self._to_order(self._unwrap(response.json()))

    def map_status(self, status_raw: str, has_tracking: bool) -> str | None:
        """Pure table lookup. Tracking-floor logic lives in the service."""
        _ = has_tracking
        return STATUS_MAP.get(status_raw)

    def parse_webhook(self, body: dict) -> ProviderWebhookEvent | None:
        event_type = str(body.get("type", ""))
        data = body.get("data", {})
        if not isinstance(data, dict) or event_type not in (
            TRACKING_EVENTS
            | REFUND_EVENTS
            | CANCEL_EVENTS
            | FAILURE_EVENTS
            | {"order_updated", "order_created"}
        ):
            return None
        order = data.get("order", data)
        shipment = data.get("shipment", {})
        return ProviderWebhookEvent(
            event_id=f"printful:{event_type}:{order.get('id', '?')}:{data.get('created', '')}",
            event_type=event_type,
            provider_order_id=str(order.get("id")) if order.get("id") is not None else None,
            status_raw=str(order.get("status", "")) or None,
            tracking_number=shipment.get("tracking_number"),
            raw=body,
        )
