"""Billing I/O contracts. Provider identifiers never appear in responses."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SavedCardResponse(BaseModel):
    id: UUID
    last4: str
    expiry_month: int
    expiry_year: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class InvoiceLineResponse(BaseModel):
    position: int
    sku: str
    title: str
    quantity: int
    unit_minor: int
    line_total_minor: int

    model_config = ConfigDict(from_attributes=True)


class InvoiceResponse(BaseModel):
    id: UUID
    number: str
    order_id: UUID
    currency: str
    subtotal_minor: int
    discount_minor: int
    shipping_minor: int
    tax_minor: int
    total_minor: int
    tax_rule: str
    shipping_rule: str
    status: str
    issued_at: datetime
    lines: list[InvoiceLineResponse]

    model_config = ConfigDict(from_attributes=True)


class CreditNoteResponse(BaseModel):
    id: UUID
    number: str
    invoice_id: UUID
    amount_minor: int
    tax_minor: int
    reason: str
    issued_at: datetime

    model_config = ConfigDict(from_attributes=True)
