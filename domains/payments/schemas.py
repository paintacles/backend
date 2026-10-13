"""Payment I/O contracts. Amounts originate server-side from the order."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PaymentResponse(BaseModel):
    id: UUID
    order_id: UUID
    amount_minor: int
    currency: str
    status: str
    provider: str
    provider_ref: str | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RefundRequest(BaseModel):
    amount_minor: int = Field(..., gt=0)
    reason: str = Field(..., pattern=r"^(defect|lost|preference|cancel_pre_production)$")


class TransactionResponse(BaseModel):
    id: UUID
    kind: str
    amount_minor: int
    status: str
    reason: str | None

    model_config = ConfigDict(from_attributes=True)
