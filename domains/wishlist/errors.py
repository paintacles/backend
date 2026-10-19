"""Wishlist errors. Each maps to one stable code in the router."""

from uuid import UUID


class WishlistFullError(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(f"the wishlist holds at most {limit} items")
        self.limit = limit


class VariantNotFoundError(Exception):
    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"variant not found: {variant_id}")
        self.variant_id = variant_id


class WishlistItemNotFoundError(Exception):
    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"not on the wishlist: {variant_id}")
        self.variant_id = variant_id


class ItemUnavailableError(Exception):
    """The saved variant cannot be bought right now; `reason` is the catalog's reason."""

    def __init__(self, variant_id: UUID, reason: str) -> None:
        super().__init__(f"variant unavailable ({reason}): {variant_id}")
        self.variant_id = variant_id
        self.reason = reason


class SpecChangedError(Exception):
    """What the customer confirmed is no longer what is for sale (price or options moved).
    Carries the fresh preview so the client can show it without another request."""

    def __init__(self, preview: object) -> None:
        super().__init__("the item changed since you confirmed it")
        self.preview = preview


class SpecTokenInvalidError(Exception):
    def __init__(self) -> None:
        super().__init__("confirm the item again")
