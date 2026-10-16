"""Admin domain errors."""

from uuid import UUID


class OverrideNotAllowedError(Exception):
    def __init__(self, order_id: UUID, status: str) -> None:
        super().__init__(f"override allowed only before charge, order is {status}: {order_id}")
        self.order_id = order_id
        self.status = status


class UnconfirmedError(Exception):
    def __init__(self) -> None:
        super().__init__("confirmed must be true — unsafe actions need explicit second intent")


class RateChangeTooLargeError(Exception):
    def __init__(self, currency: str, change_percent: float) -> None:
        super().__init__(
            f"{currency} rate would move {change_percent:.1f}%; send allow_large_change to confirm it"
        )
        self.currency = currency


class UnsupportedRateCurrencyError(Exception):
    def __init__(self, currency: str) -> None:
        super().__init__(f"{currency} is USD or not a supported currency")
        self.currency = currency
