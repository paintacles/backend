"""POD provider adapter boundary.

Core services depend on this Protocol, never on Printify/Printful SDKs
directly (principles: providers are adapters, never the core).
"""

from typing import Protocol


class ProviderAdapter(Protocol):
    name: str

    async def create_fulfillment_order(self, *, order_id: str) -> str:
        """Create the provider-side order. Returns provider order id."""
        ...

    async def cancel_fulfillment_order(self, *, provider_order_id: str) -> None:
        ...
