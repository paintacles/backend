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
