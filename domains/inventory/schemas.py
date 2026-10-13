"""Inventory I/O contracts. Quantities are ints; snapshots arrive as lists."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LocationResponse(BaseModel):
    id: UUID
    provider: str
    display_name: str
    external_ref: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class LevelSnapshot(BaseModel):
    sku: str = Field(..., min_length=1, max_length=128)
    quantity: int = Field(..., ge=0)


class SyncRequest(BaseModel):
    provider: str = Field(..., pattern=r"^(printify|printful)$")
    levels: list[LevelSnapshot] = Field(..., max_length=5000)


class LevelResponse(BaseModel):
    sku: str
    provider: str
    quantity: int
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AvailabilityResponse(BaseModel):
    sku: str
    total: int
    by_provider: dict[str, int]
