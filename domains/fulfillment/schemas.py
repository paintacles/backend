"""Fulfillment I/O contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FulfillmentResponse(BaseModel):
    id: UUID
    order_id: UUID
    provider: str
    provider_order_id: str
    status: str
    tracking_number: str | None
    tracking_url: str | None
    carrier: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class VariantMapUpsert(BaseModel):
    variant_id: UUID
    provider: str = Field(..., pattern=r"^(printify|printful|test)$")
    provider_variant_id: str = Field(..., min_length=1, max_length=255)
    print_files: dict = Field(default_factory=dict)
    provider_refs: dict | None = Field(
        None, description="Adapter ids; omit to keep what the provider sync recorded"
    )


class VariantMapResponse(BaseModel):
    id: UUID
    variant_id: UUID
    provider: str
    provider_variant_id: str
    print_files: dict
    provider_refs: dict
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
