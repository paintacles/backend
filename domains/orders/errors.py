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


# --- Admin-created bulk orders ------------------------------------------------------------


class PriceBelowFloorError(Exception):
    """The items total less than the order may: shipping, tax and cost would not be covered."""

    def __init__(self, floor_minor: int, items_minor: int) -> None:
        super().__init__(f"items total {items_minor} is below the floor {floor_minor}")
        self.floor_minor = floor_minor
        self.items_minor = items_minor


class CostUnknownError(Exception):
    """A line has no catalog cost, so no floor can be computed: fail closed."""

    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"variant has no known cost: {variant_id}")
        self.variant_id = variant_id


class MixedPrintProvidersError(Exception):
    """A bulk order must come from one print provider so the shipping discount can apply."""

    def __init__(self) -> None:
        super().__init__("a bulk order must use one print provider")


class PrintProviderUnknownError(Exception):
    """A line's variant map does not say which print provider makes it."""

    def __init__(self) -> None:
        super().__init__("a line has no print provider on its variant map")


class PrintProviderBlockedError(Exception):
    def __init__(self, print_provider_id: str) -> None:
        super().__init__(f"print provider {print_provider_id} cannot be used for bulk orders")
        self.print_provider_id = print_provider_id


class BulkRequiresPrintifyError(Exception):
    def __init__(self, provider: str) -> None:
        super().__init__(f"bulk orders need the printify provider, not {provider}")
        self.provider = provider


class BulkQuantityError(Exception):
    def __init__(self, minimum: int, maximum: int) -> None:
        super().__init__(f"a bulk order holds {minimum} to {maximum} units")
        self.minimum = minimum
        self.maximum = maximum


class ProductArchivedError(Exception):
    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"product is archived: {variant_id}")
        self.variant_id = variant_id


class ShippingNotLiveError(Exception):
    """The shipping quote fell back to saved rates, which carry no bulk discount."""

    def __init__(self, source: str) -> None:
        super().__init__(f"shipping quote is {source}, not live")
        self.source = source


class BuyerNotFoundError(Exception):
    """The customer an admin-created order is for does not exist or was deleted."""

    def __init__(self, customer_id: UUID) -> None:
        super().__init__(f"customer not found: {customer_id}")
        self.customer_id = customer_id


class VariantNotFoundError(Exception):
    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"variant not found: {variant_id}")
        self.variant_id = variant_id
