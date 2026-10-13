"""In-memory adapter for dev/test. Deterministic, no network.

Transitions: created → routed → shipped → delivered on successive get_order
calls; cancel anytime before delivered. Webhook parsing mirrors the
normalized shape so handler logic is testable without providers.
"""

from shared.providers import (
    CreateOrder,
    ProviderOrder,
    ProviderWebhookEvent,
)


class TestAdapter:
    name = "test"

    def __init__(self) -> None:
        self._orders: dict[str, dict] = {}
        self._polls: dict[str, int] = {}

    async def create_order(self, payload: CreateOrder) -> ProviderOrder:
        data = {
            "id": f"test_{payload.external_id}",
            "status": "created",
            "tracking_number": None,
        }
        self._orders[data["id"]] = data
        self._polls[data["id"]] = 0
        return self._to_order(data)

    async def cancel_order(self, *, provider_order_id: str) -> ProviderOrder:
        data = self._orders.get(provider_order_id, {"id": provider_order_id})
        if data.get("status") != "delivered":
            data["status"] = "cancelled"
        return self._to_order(data)

    async def get_order(self, *, provider_order_id: str) -> ProviderOrder:
        data = self._orders.get(provider_order_id, {"id": provider_order_id, "status": "unknown"})
        if data["status"] not in ("cancelled", "delivered"):
            self._polls[provider_order_id] = self._polls.get(provider_order_id, 0) + 1
            flow = ["created", "routed", "shipped", "delivered"]
            data["status"] = flow[min(self._polls[provider_order_id], 3)]
            if data["status"] in ("shipped", "delivered") and not data.get("tracking_number"):
                data["tracking_number"] = f"TEST{provider_order_id[-6:]}"
        return self._to_order(data)

    def _to_order(self, data: dict) -> ProviderOrder:
        return ProviderOrder(
            provider_order_id=str(data.get("id")),
            status_raw=str(data.get("status", "unknown")),
            tracking_number=data.get("tracking_number"),
            tracking_url=None,
            carrier="test-post",
            raw=data,
        )

    def map_status(self, status_raw: str, has_tracking: bool) -> str | None:
        if has_tracking:
            return "shipped"
        return {"created": "created", "routed": "routed", "cancelled": "cancelled"}.get(status_raw)

    def parse_webhook(self, body: dict) -> ProviderWebhookEvent | None:
        if body.get("provider") != "test" or "event_id" not in body:
            return None
        return ProviderWebhookEvent(
            event_id=str(body["event_id"]),
            event_type=str(body.get("event_type", "test")),
            provider_order_id=body.get("provider_order_id"),
            status_raw=body.get("status_raw"),
            tracking_number=body.get("tracking_number"),
            raw=body,
        )
