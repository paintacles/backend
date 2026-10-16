"""In-memory adapter for dev/test. Deterministic, no network.

Transitions: created → routed → shipped → delivered on successive get_order
calls; cancel anytime before delivered. Webhook parsing mirrors the
normalized shape so handler logic is testable without providers.
"""

from typing import ClassVar

from shared.providers import (
    CreateOrder,
    FulfillmentLine,
    ProviderNotFound,
    ProviderOrder,
    ProviderWebhookEvent,
    Recipient,
    ShippingDestinationRejected,
    ShippingQuote,
    ShippingUnreachable,
)


class TestAdapter:
    name = "test"

    # Class-level store: registry.get() mints a fresh instance per call, and
    # route-then-reconcile must observe the same provider-side state.
    _orders: ClassVar[dict[str, dict]] = {}
    _polls: ClassVar[dict[str, int]] = {}

    # Shipping quote knobs for tests: the answer, a country it refuses, and an outage switch.
    quote_minor: ClassVar[int] = 500
    quote_calls: ClassVar[int] = 0
    quote_unreachable: ClassVar[bool] = False
    quote_rejects: ClassVar[set[str]] = {"XX"}

    @classmethod
    def reset_shipping(cls) -> None:
        cls.quote_minor, cls.quote_calls = 500, 0
        cls.quote_unreachable, cls.quote_rejects = False, {"XX"}

    async def quote_shipping(
        self, lines: list[FulfillmentLine], recipient: Recipient, timeout: float
    ) -> ShippingQuote:
        _ = (lines, timeout)
        TestAdapter.quote_calls += 1
        if TestAdapter.quote_unreachable:
            raise ShippingUnreachable("test adapter unreachable")
        if recipient.country in TestAdapter.quote_rejects:
            raise ShippingDestinationRejected("test adapter rejects destination")
        return ShippingQuote(amount_minor=TestAdapter.quote_minor)

    async def create_order(self, payload: CreateOrder) -> ProviderOrder:
        data = {
            "id": f"test_{payload.external_id}",
            "status": "created",
            "tracking_number": None,
        }
        TestAdapter._orders[data["id"]] = data
        TestAdapter._polls[data["id"]] = 0
        return self._to_order(data)

    async def cancel_order(self, *, provider_order_id: str) -> ProviderOrder:
        data = TestAdapter._orders.get(provider_order_id, {"id": provider_order_id})
        if data.get("status") != "delivered":
            data["status"] = "cancelled"
        return self._to_order(data)

    async def get_order(self, *, provider_order_id: str) -> ProviderOrder:
        if provider_order_id not in TestAdapter._orders:
            raise ProviderNotFound(f"unknown test order: {provider_order_id}")
        data = TestAdapter._orders[provider_order_id]
        if data["status"] not in ("cancelled", "delivered"):
            TestAdapter._polls[provider_order_id] = TestAdapter._polls.get(provider_order_id, 0) + 1
            flow = ["created", "routed", "shipped", "delivered"]
            data["status"] = flow[min(TestAdapter._polls[provider_order_id], 3)]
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
        """Pure table lookup. Tracking-floor logic lives in the service."""
        _ = has_tracking
        return {
            "created": "created",
            "routed": "routed",
            "fulfilled": "fulfilled",
            "shipped": "shipped",
            "delivered": "delivered",
            "cancelled": "cancelled",
        }.get(status_raw)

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
