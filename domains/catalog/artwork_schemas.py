"""Artwork I/O contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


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
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OrderArtworkResponse(BaseModel):
    id: UUID
    order_id: UUID
    order_item_id: UUID
    asset_id: UUID
    print_url: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UploadGrantRequest(BaseModel):
    """Ask for a signed upload for one variant's artwork."""

    variant_id: UUID
    content_type: str = Field(..., min_length=1, max_length=128)
    filename: str = Field(..., min_length=1, max_length=255)  # informational only, not stored

    model_config = ConfigDict(str_strip_whitespace=True)


class UploadGrantResponse(BaseModel):
    grant_id: UUID
    storage_key: str
    upload_url: str
    expires_at: datetime  # finalize deadline; the signed URL itself lapses sooner
    max_bytes: int
