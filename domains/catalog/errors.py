"""Catalog domain errors. Raised by services, mapped to HTTP by routers."""

from uuid import UUID


class ProductNotFoundError(Exception):
    def __init__(self, product_id: UUID | str) -> None:
        super().__init__(f"product not found: {product_id}")
        self.product_id = product_id


class SlugConflictError(Exception):
    def __init__(self, slug: str) -> None:
        super().__init__(f"slug already taken: {slug}")
        self.slug = slug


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
