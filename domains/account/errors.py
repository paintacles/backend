"""Account privacy errors."""


class OpenOrdersError(Exception):
    """Orders still in flight (or recently delivered, inside the defect window)."""

    def __init__(self, order_numbers: list[str]) -> None:
        super().__init__("finish or wait out your open orders before deleting the account")
        self.order_numbers = order_numbers
