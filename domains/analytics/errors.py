"""Analytics errors. Each maps to one stable code in the router."""


class InvalidRangeError(Exception):
    def __init__(self, message: str, field: str) -> None:
        super().__init__(message)
        self.field = field
