"""Catalog domain errors. Raised by services, mapped to HTTP by routers."""

from uuid import UUID


class ProductNotFoundError(Exception):
    def __init__(self, product_id: UUID | str) -> None:
        super().__init__(f"product not found: {product_id}")
        self.product_id = product_id


class SkuConflictError(Exception):
    def __init__(self, sku: str) -> None:
        super().__init__(f"sku already taken: {sku}")
        self.sku = sku


class IllegalStatusTransitionError(Exception):
    def __init__(self, from_status: str, to_status: str) -> None:
        super().__init__(f"illegal status transition: {from_status} -> {to_status}")
        self.from_status = from_status
        self.to_status = to_status


class VariantNotFoundError(Exception):
    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"variant not found: {variant_id}")
        self.variant_id = variant_id


class PositionConflictError(Exception):
    def __init__(self, position: int) -> None:
        super().__init__(f"duplicate variant position: {position}")
        self.position = position


class ImageVariantMismatchError(Exception):
    def __init__(self, variant_id: UUID) -> None:
        super().__init__(f"variant does not belong to this product: {variant_id}")
        self.variant_id = variant_id


class ProductImageNotFoundError(Exception):
    def __init__(self, image_id: UUID | str) -> None:
        super().__init__(f"product image not found: {image_id}")
        self.image_id = image_id


class ProductNotSellableError(Exception):
    """Publish refused: going live would sell something we cannot fulfill."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("product is not sellable: " + "; ".join(reasons))
        self.reasons = reasons


class ProviderPayloadError(Exception):
    """A provider payload that must not be written (no price, no SKU, duplicate
    SKUs). Raised before any write so a bad sync leaves the catalog untouched."""

    def __init__(self, message: str) -> None:
        super().__init__(f"provider payload rejected: {message}")


class GrantNotFoundError(Exception):
    def __init__(self, grant_id: UUID) -> None:
        super().__init__(f"upload grant not found: {grant_id}")
        self.grant_id = grant_id


class GrantExpiredError(Exception):
    def __init__(self, grant_id: UUID) -> None:
        super().__init__(f"upload grant expired: {grant_id}")
        self.grant_id = grant_id


class GrantRejectedError(Exception):
    """The grant already reached a terminal state without producing artwork."""

    def __init__(self, grant_id: UUID, reason: str) -> None:
        super().__init__(f"upload grant {grant_id} cannot be finalized: {reason}")
        self.grant_id = grant_id
        self.reason = reason


class UploadMissingError(Exception):
    """Finalize was called before the bytes reached storage. The grant stays pending."""

    def __init__(self, grant_id: UUID) -> None:
        super().__init__(f"nothing has been uploaded for grant {grant_id} yet")
        self.grant_id = grant_id


class ProductArchivedError(Exception):
    def __init__(self, product_id: UUID) -> None:
        super().__init__(f"product is archived and can no longer be edited: {product_id}")
        self.product_id = product_id


class ProviderOwnedFieldError(Exception):
    """The field is written by provider sync, so an edit here would be overwritten."""

    def __init__(self, field: str, why: str) -> None:
        super().__init__(f"{field} is {why}")
        self.field = field


class InvalidVariantError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)


class PriceChangeUnconfirmedError(Exception):
    def __init__(self) -> None:
        super().__init__(
            "changing the price of a live product needs a reason (10+ characters) "
            "and confirmed: true"
        )


class BelowCostError(Exception):
    def __init__(self, sku: str, price: int, cost: int) -> None:
        super().__init__(
            f"{sku}: price {price} is at or below production cost {cost}; "
            "send allow_below_cost: true to confirm that is intended"
        )


class VariantNotDeletableError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)


class VariantOrderMismatchError(Exception):
    def __init__(self) -> None:
        super().__init__("variant_ids must list every variant of the product exactly once")


class CollectionNotFoundError(Exception):
    def __init__(self, ref: UUID | str) -> None:
        super().__init__(f"collection not found: {ref}")
        self.ref = ref


class CollectionChangeUnconfirmedError(Exception):
    """A rule change would add or drop live products and was not confirmed."""

    def __init__(self, kind_from: str, kind_to: str, added: int, removed: int) -> None:
        super().__init__(
            f"this change turns a {kind_from} collection into a {kind_to} one: "
            f"{added} live product(s) would appear and {removed} would disappear. "
            "Repeat it with confirm: true to apply it"
        )
        self.meta = {
            "kind_from": kind_from,
            "kind_to": kind_to,
            "products_added": added,
            "products_removed": removed,
        }


class MemberOrderMismatchError(Exception):
    def __init__(self) -> None:
        super().__init__("product_ids must list every pinned member of the collection exactly once")


class CollectionHasNoRuleError(Exception):
    def __init__(self, collection_id: UUID) -> None:
        super().__init__(
            f"collection {collection_id} has no rule, so there is nothing to exclude a "
            "product from: unpin it instead"
        )
        self.collection_id = collection_id


class ProductIsPinnedError(Exception):
    def __init__(self, collection_id: UUID, product_id: UUID) -> None:
        super().__init__(
            f"product {product_id} is pinned to collection {collection_id}: unpin it before "
            "excluding it"
        )


class ProductIsExcludedError(Exception):
    def __init__(self, collection_id: UUID, product_id: UUID) -> None:
        super().__init__(
            f"product {product_id} is excluded from collection {collection_id}: remove the "
            "exclusion before pinning it"
        )


class ExclusionNotFoundError(Exception):
    def __init__(self, collection_id: UUID, product_id: UUID) -> None:
        super().__init__(f"product {product_id} is not excluded from collection {collection_id}")


class MemberNotFoundError(Exception):
    def __init__(self, collection_id: UUID, product_id: UUID) -> None:
        super().__init__(f"product {product_id} is not in collection {collection_id}")


class PinOrderMismatchError(Exception):
    def __init__(self, missing: int, unexpected: int, repeated: int) -> None:
        super().__init__(
            "the order must list every pinned product exactly once "
            f"({missing} missing, {unexpected} not pinned, {repeated} repeated)"
        )
        self.missing = missing
        self.unexpected = unexpected
        self.repeated = repeated


class ProductInHighlightsError(Exception):
    """The product is one of the store's highlights, so it cannot be archived until it is taken
    off them (or the archive asks for that)."""

    def __init__(self, product_id: UUID | str, position: int) -> None:
        super().__init__(f"product is in the store highlights at position {position}")
        self.product_id = product_id
        self.position = position


class HighlightProductsError(Exception):
    """A highlight list names products that do not exist or are not live (active)."""

    def __init__(self, code: str, product_ids: list[UUID]) -> None:
        super().__init__(f"{code}: {', '.join(str(i) for i in product_ids)}")
        self.code = code  # highlight_unknown_product | highlight_not_active
        self.product_ids = product_ids


class CategoryNotFoundError(Exception):
    def __init__(self, ref: UUID | str) -> None:
        super().__init__(f"category not found: {ref}")
        self.ref = ref


class CategoryProtectedError(Exception):
    """A rule of the fallback category ("Others"): it cannot be deleted, shown to customers,
    given words or moved off the end."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class InvalidCategoryWordsError(Exception):
    def __init__(self, message: str, field: str = "words") -> None:
        super().__init__(message)
        self.field = field  # words | exclude_words: which list the request got wrong


class CategoryInUseError(Exception):
    """Deleting a category that still has products needs the owner's say-so."""

    def __init__(self, product_count: int) -> None:
        super().__init__(
            f"{product_count} product(s) belong to this category: repeat the request with "
            "confirm: true to delete it (they are matched again, or moved to move_to)"
        )
        self.product_count = product_count


class CategoryOrderMismatchError(Exception):
    def __init__(self, missing: int, unexpected: int, repeated: int) -> None:
        super().__init__(
            "the order must list every category except the fallback exactly once "
            f"({missing} missing, {unexpected} unknown, {repeated} repeated)"
        )
        self.missing = missing
        self.unexpected = unexpected
        self.repeated = repeated
