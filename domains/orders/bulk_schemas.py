"""Contracts for the admin's bulk and event order routes.

Admin-only: nothing here reaches a customer. Prices come in USD minor units and are the
admin's choice; the floor, the shipping and the tax are never inputs, the server derives them.
"""

from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domains.customers.schemas import AddressCreate


class BulkLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_id: UUID
    quantity: int = Field(..., ge=1, le=10000)
    # What one unit sells for, in USD minor units. Optional on the quote (the line is then
    # priced at its regular price so the admin can read the headroom); required on create.
    unit_price_usd_minor: int | None = Field(None, ge=1, le=100_000_000)


class _BulkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: UUID
    lines: list[BulkLineIn] = Field(..., min_length=1, max_length=50)
    address_id: UUID | None = None
    shipping_address: AddressCreate | None = None
    currency: str | None = Field(None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")

    @model_validator(mode="after")
    def _valid(self) -> Self:
        if (self.address_id is None) == (self.shipping_address is None):
            raise ValueError("provide exactly one of address_id or shipping_address")
        ids = [line.variant_id for line in self.lines]
        if len(set(ids)) != len(ids):
            raise ValueError("each variant may appear on one line only")
        if self.currency:
            self.currency = self.currency.upper()
        return self


class BulkOrderQuoteRequest(_BulkRequest):
    pass


class BulkCreateRequest(_BulkRequest):
    notify_buyer: bool = True

    @model_validator(mode="after")
    def _priced(self) -> Self:
        if any(line.unit_price_usd_minor is None for line in self.lines):
            raise ValueError("unit_price_usd_minor is required on every line")
        return self


class BulkOrderQuoteLine(BaseModel):
    variant_id: UUID
    sku: str
    title: str
    quantity: int
    cost_unit_usd_minor: int
    regular_unit_usd_minor: int
    set_unit_usd_minor: int
    unit_minor: int
    line_total_minor: int


class BulkFloor(BaseModel):
    cost_usd_minor: int
    provider_shipping_usd_minor: int
    tax_allowance_usd_minor: int
    total_usd_minor: int
    shipping_charged_usd_minor: int
    min_items_usd_minor: int
    headroom_usd_minor: int


class BulkExpectation(BaseModel):
    shipping_discount_expected: bool
    product_discount: Literal["unknown"] = "unknown"


class BulkOrderQuoteResponse(BaseModel):
    kind: str
    currency: str
    lines: list[BulkOrderQuoteLine]
    subtotal_minor: int
    shipping_minor: int
    tax_minor: int
    total_minor: int
    regular_subtotal_minor: int
    you_save_minor: int
    floor: BulkFloor
    shipping_source: str
    expectation: BulkExpectation


class BulkCreated(BaseModel):
    id: UUID
    order_number: str
    status: str
    kind: str
    customer_id: UUID
    currency: str
    total_minor: int
    pay_url: str
