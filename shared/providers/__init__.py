"""POD provider port. Core services depend on these types only — never on
provider SDKs, payload shapes, or status strings.

Sources (verified 2026-10-14 against live docs + live API):
- Printful: https://developers.printful.com/docs/ (envelope {code, result},
  Bearer token, X-PF-Store-Id for account tokens, external_id idempotency)
- Printify: https://developers.printify.com/ (Bearer + User-Agent header,
  shop-scoped /v1/shops/{shop_id}/orders.json, 600 req/min v1,
  60 req/min catalog v2 — headers authoritative)

Unknown provider statuses NEVER map to a fulfillment transition — they
return None and the raw payload is retained for operators.
"""

from typing import Protocol

from pydantic import BaseModel, Field


class ProviderError(Exception):
    """Base for all provider failures. Carries the raw payload for audit."""


class ProviderRateLimited(ProviderError):
    def __init__(self, retry_after: float, raw: dict | None = None) -> None:
        super().__init__(f"rate limited, retry after {retry_after}s")
        self.retry_after = retry_after
        self.raw = raw or {}


class ProviderNotFound(ProviderError):
    pass


class ProviderRequestRejected(ProviderError):
    """The provider understood and refused a request (4xx): not processed.

    Carries the HTTP status and provider error code so callers can tell a
    declined card from an integration fault without importing a vendor module.
    """

    def __init__(self, message: str, status_code: int = 400, code: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class ProviderAuthError(ProviderError):
    pass


class ShippingUnreachable(ProviderError):
    """The provider could not answer a shipping question in time (timeout, transport
    error, 5xx, 429, unreadable body). Callers may fall back to saved rates."""


class ShippingDestinationRejected(ProviderError):
    """The provider understood the shipping question and refused it (a 4xx): it does not
    serve that destination for those items, or the request is invalid. No fallback."""


class ProviderLineUnmapped(ProviderError):
    """An order line lacks the provider references the adapter needs to build a
    valid request. Raised before any network call, so nothing was sent."""

    def __init__(self, sku: str, reason: str) -> None:
        super().__init__(f"cannot build provider line for {sku}: {reason}")
        self.sku = sku
        self.reason = reason


class Recipient(BaseModel):
    name: str
    address1: str
    address2: str | None = None
    city: str = ""
    province: str | None = None
    postal_code: str = ""
    country: str = Field(..., min_length=2, max_length=2)
    phone: str | None = None
    email: str | None = None


class FulfillmentLine(BaseModel):
    sku: str
    quantity: int = Field(..., ge=1)
    provider_variant_id: str
    files: list[str] = Field(default_factory=list)
    # Adapter-specific ids frozen with the order (Printify: product_id,
    # blueprint_id, print_provider_id, print_positions). Core never reads them.
    provider_refs: dict = Field(default_factory=dict)


class CreateOrder(BaseModel):
    external_id: str
    recipient: Recipient
    lines: list[FulfillmentLine] = Field(..., min_length=1)


class ProviderOrder(BaseModel):
    provider_order_id: str
    status_raw: str
    tracking_number: str | None = None
    tracking_url: str | None = None
    carrier: str | None = None
    raw: dict = Field(default_factory=dict)


class ShippingQuote(BaseModel):
    """What the provider would charge to ship these lines to this recipient (USD)."""

    method: str = "standard"
    amount_minor: int = Field(..., ge=0)
    currency: str = "USD"
    raw: dict = Field(default_factory=dict)


class ShippingProfile(BaseModel):
    """One published shipping rate: flat cost for the first item and for each additional
    item, for a set of provider variants and destination countries."""

    variant_ids: list[int]
    countries: list[str]
    first_item_minor: int = Field(..., ge=0)
    additional_item_minor: int = Field(..., ge=0)
    currency: str = "USD"


class ShippingProfiles(BaseModel):
    handling_days: int | None = None
    profiles: list[ShippingProfile] = Field(default_factory=list)


class ProviderWebhookEvent(BaseModel):
    event_id: str
    event_type: str
    provider_order_id: str | None = None
    status_raw: str | None = None
    tracking_number: str | None = None
    tracking_url: str | None = None
    carrier: str | None = None
    raw: dict = Field(default_factory=dict)


class ProviderAdapter(Protocol):
    name: str

    async def create_order(self, payload: CreateOrder) -> ProviderOrder:
        """Create the provider-side order. Idempotent on external_id."""
        ...

    async def cancel_order(self, *, provider_order_id: str) -> ProviderOrder: ...

    async def get_order(self, *, provider_order_id: str) -> ProviderOrder: ...

    def map_status(self, status_raw: str, has_tracking: bool) -> str | None:
        """Raw provider status → our fulfillment state, or None if unknown."""
        ...

    def parse_webhook(self, body: dict) -> ProviderWebhookEvent | None:
        """Provider webhook body → normalized event, or None if unrecognized."""
        ...
