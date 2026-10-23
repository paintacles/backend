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


class ShippingUnavailableError(Exception):
    """Shipping cannot be priced right now: the provider could not be asked and no fresh
    saved rates exist (or the provider cannot quote at all). Retryable; never guess a fee."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"shipping unavailable: {reason}")
        self.reason = reason


class DestinationNotServedError(Exception):
    def __init__(self, country: str, reason: str = "not served") -> None:
        super().__init__(f"cannot ship to {country}: {reason}")
        self.country = country


class HoldNotElapsedError(Exception):
    """An automatic actor tried to route an order still inside its production hold."""

    def __init__(self, release_at: object) -> None:
        super().__init__(f"order is held until {release_at}")
        self.release_at = release_at


class GiftNeedsOwnerError(Exception):
    """An automatic actor tried to route a gift order: the owner adds its message by hand."""

    def __init__(self, order_id: object) -> None:
        super().__init__(f"gift order {order_id} is sent to print by the owner, not automatically")
        self.order_id = order_id


class HoldActiveError(Exception):
    """An admin tried to route a held order without confirming the early release."""

    def __init__(self, release_at: object) -> None:
        super().__init__(f"order is held until {release_at}; confirm_early_release releases it now")
        self.release_at = release_at


class GiftHoldActiveError(Exception):
    """An admin tried to release a gift order inside its refund hold. Unlike other orders it
    cannot be released early: the owner handles it only once the customer can no longer cancel
    during the hold. Not a HoldActiveError: its code must not offer confirm_early_release."""

    def __init__(self, release_at: object) -> None:
        super().__init__(f"gift order is in its refund hold until {release_at}")
        self.release_at = release_at
