"""Quotes domain errors."""

from uuid import UUID


class QuoteNotFoundError(Exception):
    def __init__(self, quote_id: UUID) -> None:
        super().__init__(f"quote not found: {quote_id}")
        self.quote_id = quote_id


class VariantNotFoundError(Exception):
    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"variant not found: {variant_id}")
        self.variant_id = variant_id


class ProductNotFoundError(Exception):
    def __init__(self, product_id: UUID) -> None:
        super().__init__(f"product not found: {product_id}")
        self.product_id = product_id


class InactiveCatalogItemError(Exception):
    def __init__(self, item_id: UUID, reason: str = "inactive") -> None:
        super().__init__(f"catalog item {item_id} is not active ({reason})")
        self.item_id = item_id
        self.reason = reason


class DuplicatePendingQuoteError(Exception):
    def __init__(self, item_id: UUID) -> None:
        super().__init__(f"a pending quote request already exists for item: {item_id}")
        self.item_id = item_id


class TooManyCustomRequestsError(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(f"the customer already has {limit} custom design requests waiting")
        self.limit = limit


class QuantityBelowMinimumError(Exception):
    def __init__(self, quantity: int, minimum: int = 20) -> None:
        super().__init__(f"quantity {quantity} is below minimum bulk threshold {minimum}")
        self.quantity = quantity
        self.minimum = minimum


class DeliveryDateTooSoonError(Exception):
    def __init__(self, target_date: str) -> None:
        super().__init__(
            f"target delivery date {target_date} must be at least 7 days in the future"
        )
        self.target_date = target_date


class InvalidQuoteTransitionError(Exception):
    def __init__(self, from_status: str, to_status: str) -> None:
        super().__init__(f"illegal quote transition: {from_status} -> {to_status}")
        self.from_status = from_status
        self.to_status = to_status


class DeclineReasonRequiredError(Exception):
    def __init__(self) -> None:
        super().__init__("decline_reason is required when marking a quote as declined")
