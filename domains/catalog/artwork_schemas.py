"""Artwork I/O contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ArtworkResponse(BaseModel):
    id: UUID
    owner_type: str
    owner_id: UUID
    storage_key: str
    sha256: str
    byte_size: int
    content_type: str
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
    filename: str
    content_type: str


class UploadGrantResponse(BaseModel):
    storage_key: str
    upload_url: str
