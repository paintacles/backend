"""Printify adapter. Docs: https://developers.printify.com/

Auth: `Authorization: Bearer <token>` (1-year personal tokens) plus a
mandatory `User-Agent` header. All fulfillment calls are shop-scoped:
`/v1/shops/{shop_id}/orders.json`. Idempotency: our order id travels as
`external_id`. Rate limits: 600 req/min on v1, 60 req/min on catalog v2
(headers authoritative; 429 → backoff in http.py).

Order statuses (verified 2026-10-14 against live docs + live API):
pending, on-hold, cost-calculation, payment-not-received → created;
sending-to-production (+delegate variants), in-production → routed;
fulfilled, partially-fulfilled → fulfilled; canceled (1 L) → cancelled.
shipped/delivered never appear as order `status` (they arrive via
shipment webhook events); mappings kept as safety. Anything else maps
to None: recorded, never transitioned.
"""

import hashlib
import hmac
from collections.abc import AsyncIterator

import httpx2

from domains.fulfillment.adapters.http import request as call
from shared.providers import (
    CreateOrder,
    FulfillmentLine,
    ProviderError,
    ProviderLineUnmapped,
    ProviderNotFound,
    ProviderOrder,
    ProviderWebhookEvent,
    Recipient,
    ShippingDestinationRejected,
    ShippingProfile,
    ShippingProfiles,
    ShippingQuote,
    ShippingUnreachable,
)

BASE_URL = "https://api.printify.com/v1"

STATUS_MAP: dict[str, str] = {
    "pending": "created",
    "on-hold": "created",
    "cost-calculation": "created",
    "payment-not-received": "created",
    "sending-to-production": "routed",
    "sending_to_production_delegate": "routed",
    "sending_to_production_delegate_sync": "routed",
    "in-production": "routed",
    "fulfilled": "fulfilled",
    "partially-fulfilled": "fulfilled",
    "canceled": "cancelled",
    # Safety: never emitted as order `status` per docs, but pass through
    # if they ever appear (shipment state arrives via webhook synthesis).
    "shipped": "shipped",
    "delivered": "delivered",
}

# Webhook topics acted on (live Events table, verified 2026-10-14).
# `order:cancelled` does not exist (real spelling is order status
# `canceled`, delivered via `order:updated`). Product publish topics carry
# no order — `succeeded` enqueues a content refresh, others record only.
# Unknown topics parse to None (recorded only).
WEBHOOK_TOPICS = {
    "order:created",
    "order:updated",
    "order:sent-to-production",
    "order:shipment:created",
    "order:shipment:delivered",
    "product:created",
    "product:updated",
    "product:deleted",
    "product:publish:started",
    "product:publish:succeeded",
    "product:publish:failed",
}

# Printify's shipping_method for Standard. Every order we send uses it: bulk shipping discounts
# apply only to Standard, and the buyer's shipping is quoted for it.
PRINTIFY_STANDARD_SHIPPING = 1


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
    def build_address(recipient: Recipient) -> dict[str, str]:
        """`address_to` exactly as orders and shipping quotes both send it, so a quote and
        the order that follows it cannot disagree about where the parcel goes."""
        parts = recipient.name.split(" ", 1)
        first_name, last_name = parts[0], (parts[1] if len(parts) > 1 else "")
        address_to: dict[str, str] = {
            "first_name": first_name,
            "last_name": last_name,
            "country": recipient.country,
            "region": recipient.province or "",
            "address1": recipient.address1,
            "address2": recipient.address2 or "",
            "city": recipient.city,
            "zip": recipient.postal_code,
        }
        # Omit empty contact fields: Printify validates email/phone when
        # present, and "" fails validation.
        if recipient.email:
            address_to["email"] = recipient.email
        if recipient.phone:
            address_to["phone"] = recipient.phone
        return address_to

    @staticmethod
    def build_quote_line_items(lines: list[FulfillmentLine]) -> list[dict]:
        """Shipping-quote lines: existing product (`product_id` + `variant_id`)."""
        items: list[dict] = []
        for line in lines:
            product_id = (line.provider_refs or {}).get("product_id")
            try:
                variant_id = int(line.provider_variant_id)
            except ValueError:
                raise ProviderLineUnmapped(line.sku, "provider variant id is not numeric") from None
            if not product_id:
                raise ProviderLineUnmapped(line.sku, "no product_id to quote shipping")
            items.append(
                {"product_id": str(product_id), "variant_id": variant_id, "quantity": line.quantity}
            )
        return items

    async def quote_shipping(
        self, lines: list[FulfillmentLine], recipient: Recipient, timeout: float
    ) -> ShippingQuote:
        """Live shipping price for a cart: `POST /shops/{shop}/orders/shipping.json`.

        Returns the `standard` method (the one orders are placed with) in USD cents.
        Timeouts, transport errors, 5xx and 429 raise ShippingUnreachable (the caller may
        use saved rates); any other 4xx raises ShippingDestinationRejected (it must not).
        """
        body = {
            "line_items": self.build_quote_line_items(lines),
            "address_to": self.build_address(recipient),
        }
        try:
            response = await self._client.post(
                f"/shops/{self._shop_id}/orders/shipping.json",
                json=body,
                timeout=httpx2.Timeout(timeout, connect=min(timeout, 2.0)),
            )
        except httpx2.HTTPError as exc:
            raise ShippingUnreachable(f"printify shipping quote: {type(exc).__name__}") from exc
        if response.status_code in (401, 403, 429) or response.status_code >= 500:
            raise ShippingUnreachable(f"printify shipping quote: HTTP {response.status_code}")
        if response.status_code >= 400:
            raise ShippingDestinationRejected(
                f"printify shipping quote rejected: HTTP {response.status_code}"
            )
        try:
            data = response.json()
            amount = data["standard"]
        except ValueError, KeyError, TypeError:
            raise ShippingUnreachable("printify shipping quote: unreadable response") from None
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
            raise ShippingUnreachable("printify shipping quote: bad amount")
        return ShippingQuote(method="standard", amount_minor=amount, currency="USD", raw=data)

    async def fetch_shipping_profiles(
        self, blueprint_id: int, print_provider_id: int
    ) -> ShippingProfiles:
        """Published shipping rates for one blueprint at one print provider (catalog API)."""
        response = await call(
            self._client,
            "GET",
            f"/catalog/blueprints/{blueprint_id}/print_providers/{print_provider_id}/shipping.json",
        )
        return self.parse_shipping_profiles(response.json())

    @staticmethod
    def parse_shipping_profiles(data: object) -> ShippingProfiles:
        if not isinstance(data, dict) or not isinstance(data.get("profiles"), list):
            raise ProviderError("printify shipping profiles: unexpected response shape")
        profiles = []
        for raw in data["profiles"]:
            try:
                first, additional = raw["first_item"], raw["additional_items"]
                if first.get("currency") != "USD" or additional.get("currency") != "USD":
                    raise ProviderError("printify shipping profiles: non-USD currency")
                profiles.append(
                    ShippingProfile(
                        variant_ids=[int(v) for v in raw["variant_ids"]],
                        countries=[str(c) for c in raw["countries"]],
                        first_item_minor=int(first["cost"]),
                        additional_item_minor=int(additional["cost"]),
                    )
                )
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise ProviderError("printify shipping profiles: malformed profile") from exc
        handling = data.get("handling_time")
        days = None
        if isinstance(handling, dict) and isinstance(handling.get("value"), int):
            unit = handling.get("unit")
            days = (
                handling["value"] * (7 if unit == "week" else 1)
                if unit in ("day", "week")
                else None
            )
        return ShippingProfiles(handling_days=days, profiles=profiles)

    @staticmethod
    def build_line_items(lines: list[FulfillmentLine]) -> list[dict]:
        """Order lines in the shapes Printify documents for POST orders.json.

        With print files: "create a product with an order" (print_provider_id +
        blueprint_id + variant_id + print_areas{position: url}), positions taken
        in order from the refs frozen at checkout. Without files: "order an
        existing product" (product_id + variant_id). Anything we cannot express
        exactly raises ProviderLineUnmapped, so a paid order is held for review
        instead of being sent in a shape the provider would reject or misprint.
        """
        items: list[dict] = []
        for line in lines:
            refs = line.provider_refs or {}
            try:
                variant_id = int(line.provider_variant_id)
            except ValueError:
                raise ProviderLineUnmapped(line.sku, "provider variant id is not numeric") from None
            if line.files:
                provider_id = refs.get("print_provider_id")
                blueprint_id = refs.get("blueprint_id")
                positions = refs.get("print_positions") or []
                if not isinstance(provider_id, int) or not isinstance(blueprint_id, int):
                    raise ProviderLineUnmapped(
                        line.sku, "missing print_provider_id or blueprint_id"
                    )
                if not positions or len(line.files) > len(positions):
                    raise ProviderLineUnmapped(
                        line.sku,
                        f"{len(line.files)} print file(s) for {len(positions)} print position(s)",
                    )
                items.append(
                    {
                        "print_provider_id": provider_id,
                        "blueprint_id": blueprint_id,
                        "variant_id": variant_id,
                        "quantity": line.quantity,
                        "print_areas": dict(zip(positions, line.files, strict=False)),
                    }
                )
            else:
                product_id = refs.get("product_id")
                if not product_id:
                    raise ProviderLineUnmapped(line.sku, "no print files and no product_id")
                items.append(
                    {
                        "product_id": str(product_id),
                        "variant_id": variant_id,
                        "quantity": line.quantity,
                    }
                )
        return items

    @staticmethod
    def _tracking(data: dict) -> tuple[str | None, str | None, str | None]:
        """Order-detail `shipments` shape: {carrier, number, url}.

        Docs shape is `number`/`url` (not `tracking_number`/`tracking_url`);
        the `tracking_*` keys are kept as fallback for forward tolerance.
        """
        shipments = data.get("shipments")
        if isinstance(shipments, list) and shipments:
            first = shipments[0] if isinstance(shipments[0], dict) else {}
            return (
                first.get("number") or first.get("tracking_number"),
                first.get("url") or first.get("tracking_url"),
                first.get("carrier"),
            )
        return None, None, None

    @staticmethod
    def _event_tracking(data: dict) -> tuple[str | None, str | None, str | None]:
        """Webhook `resource.data` shape: {carrier: {code, tracking_number,
        tracking_url?}, ...}. Returns (number, url, carrier)."""
        carrier = data.get("carrier")
        if isinstance(carrier, dict):
            return (
                carrier.get("tracking_number") or carrier.get("number"),
                carrier.get("tracking_url") or carrier.get("url"),
                carrier.get("code") or carrier.get("carrier"),
            )
        return None, None, None

    @staticmethod
    def verify_signature(raw_body: bytes, signature: str | None, secret: str) -> bool:
        """Validate `X-Pfy-Signature: sha256={hmac_hex(body, secret)}`."""
        if not signature or not signature.startswith("sha256="):
            return False
        digest = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, f"sha256={digest}")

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

    async def create_order(
        self, payload: CreateOrder, shipping_method: int = PRINTIFY_STANDARD_SHIPPING
    ) -> ProviderOrder:
        if shipping_method not in (1, 2, 3, 4):
            raise ValueError(f"unknown Printify shipping_method: {shipping_method}")
        address_to = self.build_address(payload.recipient)
        body = {
            "external_id": payload.external_id,
            "send_shipping_notification": False,  # ours (task 18), never theirs
            "shipping_method": shipping_method,
            "address_to": address_to,
            "line_items": self.build_line_items(payload.lines),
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

    async def send_to_production(self, *, provider_order_id: str) -> ProviderOrder:
        """Explicit production trigger (stores on Manual approval need it;
        auto-approve stores send automatically within 24h)."""
        response = await call(
            self._client,
            "POST",
            f"/shops/{self._shop_id}/orders/{provider_order_id}/send_to_production.json",
        )
        data = response.json()
        return self._to_order(data if isinstance(data, dict) else {})

    async def delete_product(self, *, product_id: str) -> None:
        """Delete a product from the shop, design and all. Used when an event product is
        retired, so a customer's custom design does not outlive its order at the provider.

        A product that is already gone counts as deleted, so a retry after a partial failure
        finishes the job. A 429, a 5xx or a network failure raises a ProviderError (the caller
        leaves the product and tries again later); a refusal for credentials raises
        ProviderAuthError. The product's contents are never logged."""
        try:
            await call(self._client, "DELETE", f"/shops/{self._shop_id}/products/{product_id}.json")
        except ProviderNotFound:
            return
        except httpx2.HTTPError as exc:
            raise ProviderError(f"printify product delete: {type(exc).__name__}") from exc

    # --- Catalog reads (used by catalog sync; no local state touched) ---

    async def list_shop_products(self, *, page: int = 1, limit: int = 10) -> dict:
        response = await call(
            self._client, "GET", f"/shops/{self._shop_id}/products.json?page={page}&limit={limit}"
        )
        data = response.json()
        return data if isinstance(data, dict) else {}

    async def iter_shop_products(self, *, limit: int = 50) -> AsyncIterator[dict]:
        """Yield each product dictionary across all pages from the shop catalog."""
        page = 1
        while True:
            payload = await self.list_shop_products(page=page, limit=limit)
            items = payload.get("data") if isinstance(payload, dict) else payload
            if not isinstance(items, list) or not items:
                break
            for item in items:
                if isinstance(item, dict):
                    yield item
            last_page = payload.get("last_page") if isinstance(payload, dict) else None
            if isinstance(last_page, int) and page >= last_page:
                break
            if len(items) < limit:
                break
            page += 1

    async def get_shop_product(self, *, printify_product_id: str) -> dict:
        response = await call(
            self._client, "GET", f"/shops/{self._shop_id}/products/{printify_product_id}.json"
        )
        data = response.json()
        return data if isinstance(data, dict) else {}

    async def get_blueprint(self, *, blueprint_id: int) -> dict:
        """The supplier catalog's entry for a blank: `title`, `brand`, `model` (and more)."""
        response = await call(self._client, "GET", f"/catalog/blueprints/{blueprint_id}.json")
        data = response.json()
        return data if isinstance(data, dict) else {}

    async def get_size_guide(self, *, blueprint_id: int) -> dict:
        response = await call(
            self._client, "GET", f"/catalog/blueprints/{blueprint_id}/size_guide.json"
        )
        data = response.json()
        return data if isinstance(data, dict) else {}

    # --- Publish handshake (the channel must report the listing outcome) ---

    async def confirm_publish_succeeded(self, *, printify_product_id: str, external: dict) -> None:
        """Close a publish request for the channel: our storefront lists the product,
        referenced by `external`. For an API-linked shop Printify holds the product
        unpublished until this (or `publishing_failed.json`) arrives."""
        response = await call(
            self._client,
            "POST",
            f"/shops/{self._shop_id}/products/{printify_product_id}/publishing_succeeded.json",
            json={"external": external},
        )
        _ = response.json()

    async def confirm_publish_failed(self, *, printify_product_id: str, reason: str) -> None:
        """Close a publish request as refused, with a why. Printify then marks the
        attempt failed in the dashboard instead of leaving it pending forever."""
        response = await call(
            self._client,
            "POST",
            f"/shops/{self._shop_id}/products/{printify_product_id}/publishing_failed.json",
            json={"reason": reason},
        )
        _ = response.json()

    def map_status(self, status_raw: str, has_tracking: bool) -> str | None:
        """Pure table lookup. Tracking-floor logic lives in the service."""
        _ = has_tracking
        return STATUS_MAP.get(status_raw)

    def parse_webhook(self, body: dict) -> ProviderWebhookEvent | None:
        """Live shape: {id, type, created_at, resource: {id, type, data}}.

        `order:created` / `order:sent-to-production` carry only `{shop_id}`;
        `order:updated` carries `{shop_id, status}`; shipment events carry
        `{shop_id, shipped_at/delivered_at, carrier: {code, tracking_number,
        tracking_url?}, skus[]}`. Status is synthesized for production and
        shipment events so the service can transition on them.
        """
        topic = str(body.get("type") or body.get("topic", ""))
        if topic not in WEBHOOK_TOPICS:
            return None
        resource = body.get("resource", body.get("data", {}))
        if not isinstance(resource, dict):
            return None
        event_id = str(
            body.get("id") or body.get("event_id") or f"printify:{topic}:{resource.get('id', '?')}"
        )
        if topic.startswith("product:"):
            # Product events reference a shop product, never an order.
            rid = resource.get("id")
            return ProviderWebhookEvent(
                event_id=event_id,
                event_type=topic,
                provider_order_id=None,
                status_raw=None,
                raw={**body, "_printify_product_id": str(rid) if rid is not None else None},
            )
        data = resource.get("data")
        data = data if isinstance(data, dict) else {}
        provider_order_id = resource.get("id")
        provider_order_id = str(provider_order_id) if provider_order_id is not None else None
        number, url, carrier = self._event_tracking(data)
        if topic == "order:updated":
            status_raw = str(data.get("status", "")) or None
        elif topic == "order:sent-to-production":
            status_raw = "sending-to-production"
        elif topic == "order:shipment:created":
            status_raw = "fulfilled"  # tracking floor promotes to shipped
        elif topic == "order:shipment:delivered":
            status_raw = "delivered"
        else:  # order:created carries no status
            status_raw = None
        return ProviderWebhookEvent(
            event_id=event_id,
            event_type=topic,
            provider_order_id=provider_order_id,
            status_raw=status_raw,
            tracking_number=number,
            tracking_url=url,
            carrier=carrier,
            raw=body,
        )
