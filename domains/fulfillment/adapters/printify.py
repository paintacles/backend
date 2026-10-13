"""Printify adapter. Docs: https://developers.printify.com/

Auth: `Authorization: Bearer <token>` (1-year personal tokens) plus a
mandatory `User-Agent` header. All fulfillment calls are shop-scoped:
`/v1/shops/{shop_id}/orders.json`. Idempotency: our order id travels as
`external_id`. Rate limit: 600 req/min global (429 → backoff in http.py).

Order statuses (pinned from docs + integration traffic — see note below):
on-hold, in-production, shipped, delivered, cancelled. Anything else maps
to None: recorded, never transitioned.
NOTE (integration pinning): exact Printify status strings and webhook topic
names must be re-verified against sandbox responses when live credentials
land (docs/marketing pages drift). The unknown-passthrough discipline means
a drifted string degrades to "record, don't mis-transition" — safe by
default. Update STATUS_MAP + WEBHOOK_TOPICS below, never the callers.
"""

import httpx2

from domains.fulfillment.adapters.http import request as call
from shared.providers import (
    CreateOrder,
    ProviderOrder,
    ProviderWebhookEvent,
)

BASE_URL = "https://api.printify.com/v1"

STATUS_MAP: dict[str, str] = {
    "on-hold": "created",
    "in-production": "routed",
    "shipped": "shipped",
    "delivered": "delivered",
    "cancelled": "cancelled",
}

# Webhook topics acted on. Unknown topics parse to None (recorded only).
WEBHOOK_TOPICS = {
    "order:created",
    "order:updated",
    "order:shipment:created",
    "order:cancelled",
}


class PrintifyAdapter:
    name = "printify"

    def __init__(self, token: str, shop_id: str, app_name: str = "paintacles") -> None:
        self._shop_id = shop_id
        self._client = httpx2.AsyncClient(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {token}", "User-Agent": app_name},
        )

    def _base(self) -> str:
        return f"/shops/{self._shop_id}/orders.json"

    @staticmethod
    def _tracking(data: dict) -> tuple[str | None, str | None, str | None]:
        shipments = data.get("shipments")
        if isinstance(shipments, list) and shipments:
            first = shipments[0] if isinstance(shipments[0], dict) else {}
            return (
                first.get("tracking_number") or first.get("number"),
                first.get("tracking_url") or first.get("url"),
                first.get("carrier"),
            )
        return None, None, None

    def _to_order(self, data: dict) -> ProviderOrder:
        number, url, carrier = self._tracking(data)
        return ProviderOrder(
            provider_order_id=str(data.get("id")),
            status_raw=str(data.get("status", "unknown")),
            tracking_number=number,
            tracking_url=url,
            carrier=carrier,
            raw=data,
        )

    async def create_order(self, payload: CreateOrder) -> ProviderOrder:
        body = {
            "external_id": payload.external_id,
            "send_shipping_notification": False,  # ours (task 18), never theirs
            "shipping_method": 1,
            "address_to": {
                "first_name": payload.recipient.name.split(" ", 1)[0],
                "last_name": payload.recipient.name.split(" ", 1)[-1],
                "email": payload.recipient.email or "",
                "phone": payload.recipient.phone or "",
                "country": payload.recipient.country,
                "region": payload.recipient.province or "",
                "address1": payload.recipient.address1,
                "address2": payload.recipient.address2 or "",
                "city": payload.recipient.city,
                "zip": payload.recipient.postal_code,
            },
            "line_items": [
                {
                    "variant_id": int(line.provider_variant_id),
                    "quantity": line.quantity,
                    "print_files": [{"url": url} for url in line.files],
                }
                for line in payload.lines
            ],
        }
        response = await call(self._client, "POST", self._base(), json=body)
        data = response.json()
        return self._to_order(data.get("data", data) if isinstance(data, dict) else data)

    async def cancel_order(self, *, provider_order_id: str) -> ProviderOrder:
        response = await call(
            self._client, "POST", f"/shops/{self._shop_id}/orders/{provider_order_id}/cancel.json"
        )
        data = response.json()
        return self._to_order(data if isinstance(data, dict) else {})

    async def get_order(self, *, provider_order_id: str) -> ProviderOrder:
        response = await call(
            self._client, "GET", f"/shops/{self._shop_id}/orders/{provider_order_id}.json"
        )
        data = response.json()
        return self._to_order(data if isinstance(data, dict) else {})

    def map_status(self, status_raw: str, has_tracking: bool) -> str | None:
        """Pure table lookup. Tracking-floor logic lives in the service."""
        _ = has_tracking
        return STATUS_MAP.get(status_raw)

    def parse_webhook(self, body: dict) -> ProviderWebhookEvent | None:
        topic = str(body.get("type") or body.get("topic", ""))
        if topic not in WEBHOOK_TOPICS:
            return None
        resource = body.get("resource", body.get("data", {}))
        if not isinstance(resource, dict):
            return None
        number, _, _ = self._tracking(resource)
        event_id = str(
            body.get("id") or body.get("event_id") or f"printify:{topic}:{resource.get('id', '?')}"
        )
        return ProviderWebhookEvent(
            event_id=event_id,
            event_type=topic,
            provider_order_id=str(resource.get("id")) if resource.get("id") is not None else None,
            status_raw=str(resource.get("status", "")) or None,
            tracking_number=number,
            raw=body,
        )
