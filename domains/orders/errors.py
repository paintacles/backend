"""Order domain errors."""

from uuid import UUID


class CartNotFoundError(Exception):
    def __init__(self, cart_id: UUID) -> None:
        super().__init__(f"cart not found: {cart_id}")
        self.cart_id = cart_id


class CartEmptyError(Exception):
    def __init__(self, cart_id: UUID) -> None:
        super().__init__(f"cart is empty: {cart_id}")
        self.cart_id = cart_id


class CartConvertedError(Exception):
    def __init__(self, cart_id: UUID) -> None:
        super().__init__(f"cart already converted: {cart_id}")
        self.cart_id = cart_id


class VariantUnavailableError(Exception):
    def __init__(self, variant_id: UUID, reason: str = "unavailable") -> None:
        super().__init__(f"variant unavailable ({reason}): {variant_id}")
        self.variant_id = variant_id
        self.reason = reason


class CartItemNotFoundError(Exception):
    def __init__(self, item_id: UUID) -> None:
        super().__init__(f"cart item not found: {item_id}")
        self.item_id = item_id


class PriceChangedError(Exception):
    """The total shown to the customer is not the total the server computes now."""

    def __init__(self, total_minor: int, currency: str, quote: object | None = None) -> None:
        super().__init__("the price changed since it was shown")
        self.total_minor = total_minor
        self.currency = currency
        # The quote the server computed now (a service Quote), so the client can show it.
        self.quote = quote


class OrderInProductionError(Exception):
    def __init__(self, order_id: UUID, status: str) -> None:
        super().__init__(f"order is already {status}: it can no longer be cancelled")
        self.order_id = order_id
        self.status = status


class OrderNotFoundError(Exception):
    def __init__(self, order_id: UUID) -> None:
        super().__init__(f"order not found: {order_id}")
        self.order_id = order_id


class IllegalOrderTransitionError(Exception):
    def __init__(self, from_status: str, to_status: str) -> None:
        super().__init__(f"illegal order transition: {from_status} -> {to_status}")
        self.from_status = from_status
        self.to_status = to_status


class UnsupportedCurrencyError(Exception):
    def __init__(self, currency: str) -> None:
        super().__init__(f"unsupported currency: {currency}")
        self.currency = currency
