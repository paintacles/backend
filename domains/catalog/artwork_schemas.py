"""Artwork I/O contracts."""

from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from shared.storage import r2


class ArtworkResponse(BaseModel):
    id: UUID
    owner_type: str
    owner_id: UUID
    storage_key: str
    sha256: str
    byte_size: int
    content_type: str
    width_px: int | None  # None for PDFs (no raster size)
    height_px: int | None
    placement: str | None = None  # product artwork only: the print position
    source: str = "admin"
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ProductArtworkResponse(BaseModel):
    """The current artwork file for one print position of a product (admin views)."""

    id: UUID
    placement: str
    source: str  # "admin" (uploaded here) or "printify" (fetched by sync)
    content_type: str
    byte_size: int
    sha256: str
    width_px: int | None
    height_px: int | None
    storage_key: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def url(self) -> str | None:
        """Short-lived signed link to the print file; None when storage is not configured."""
        try:
            return r2.presigned_download_url(self.storage_key, expires_in=3600)
        except r2.StorageError:
            return None


class OrderArtworkResponse(BaseModel):
    id: UUID
    order_id: UUID
    order_item_id: UUID
    asset_id: UUID
    print_url: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


PLACEMENT_PATTERN = r"^[a-z0-9_]{1,32}$"  # a print position: front, back, neck_label, ...


class UploadGrantRequest(BaseModel):
    """Ask for a signed upload for one variant's artwork, or for one print position of a
    product (`product_id` + `placement`). Exactly one owner."""

    variant_id: UUID | None = None
    product_id: UUID | None = None
    placement: str | None = Field(None, pattern=PLACEMENT_PATTERN)
    content_type: str = Field(..., min_length=1, max_length=128)
    filename: str = Field(..., min_length=1, max_length=255)  # informational only, not stored

    model_config = ConfigDict(str_strip_whitespace=True)

    @model_validator(mode="after")
    def _one_owner(self) -> Self:
        if (self.variant_id is None) == (self.product_id is None):
            raise ValueError("provide exactly one of variant_id or product_id")
        if self.product_id is not None and self.placement is None:
            raise ValueError("placement is required with product_id")
        if self.variant_id is not None and self.placement is not None:
            raise ValueError("placement applies to product_id only")
        return self


class UploadGrantResponse(BaseModel):
    grant_id: UUID
    owner_type: str  # "variant" or "product"
    owner_id: UUID
    placement: str | None  # product grants only
    storage_key: str
    upload_url: str
    expires_at: datetime  # finalize deadline; the signed URL itself lapses sooner
    max_bytes: int
