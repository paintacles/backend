"""Fulfillment domain errors."""

from uuid import UUID


class FulfillmentNotFoundError(Exception):
    def __init__(self, fulfillment_id: UUID) -> None:
        super().__init__(f"fulfillment not found: {fulfillment_id}")
        self.fulfillment_id = fulfillment_id


class AlreadyRoutedError(Exception):
    def __init__(self, order_id: UUID) -> None:
        super().__init__(f"order already routed: {order_id}")
        self.order_id = order_id


class MissingVariantMapError(Exception):
    def __init__(self, identifier: str, provider: str) -> None:
        super().__init__(f"no {provider} mapping for variant: {identifier}")
        self.identifier = identifier
        self.provider = provider


class MissingProviderRefsError(Exception):
    def __init__(self, sku: str, provider: str, reason: str) -> None:
        super().__init__(f"cannot build a {provider} order line for {sku}: {reason}")
        self.sku = sku
        self.provider = provider
        self.reason = reason


class MissingPrintFilesError(Exception):
    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"no print files for variant: {variant_id} (artwork not frozen)")
        self.variant_id = variant_id


class IllegalFulfillmentTransitionError(Exception):
    def __init__(self, from_status: str, to_status: str) -> None:
        super().__init__(f"illegal fulfillment transition: {from_status} -> {to_status}")
        self.from_status = from_status
        self.to_status = to_status


class CancelNotAllowedError(Exception):
    def __init__(self, fulfillment_id: UUID, status: str) -> None:
        super().__init__(f"cancel not allowed from {status}: {fulfillment_id}")
        self.fulfillment_id = fulfillment_id
        self.status = status
