"""Webhook I/O contracts."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ClaimResponse(BaseModel):
    id: UUID
    provider: str
    provider_order_id: str | None
    order_id: UUID
    kind: str
    status: str
    evidence: dict
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ClaimStatusUpdate(BaseModel):
    status: str = Field(..., pattern=r"^(approved|denied)$")


class ProcessedEventResponse(BaseModel):
    id: UUID
    provider: str
    event_id: str
    applied: bool
    note: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
