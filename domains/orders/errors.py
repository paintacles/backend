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
    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"variant unavailable: {variant_id}")
        self.variant_id = variant_id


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
