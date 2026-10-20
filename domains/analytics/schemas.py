"""Insight contract. A row carries a group label, a month and a number, and nothing that could
name a person: there is no id, name, address or amount field to fill by mistake."""

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class InsightName(StrEnum):
    SALES_BY_COLLECTION = "sales_by_collection"
    ORDERS_BY_COUNTRY = "orders_by_country"
    REFUNDS_BY_REASON = "refunds_by_reason"
    SHIP_DAYS_BY_COUNTRY = "ship_days_by_country"
    DELIVERY_DAYS_BY_COUNTRY = "delivery_days_by_country"
    VISITS_BY_DEVICE = "visits_by_device"
    VISITS_BY_COUNTRY = "visits_by_country"


class InsightUnit(StrEnum):
    ORDERS = "orders"
    REFUNDS = "refunds"
    DAYS = "days"
    VISITS = "visits"


class InsightRow(BaseModel):
    group: str
    month: str  # UTC calendar month, YYYY-MM
    # Orders, refunds, visits or median days according to the insight's unit; None when withheld.
    count: int | None
    withheld: bool

    model_config = ConfigDict(extra="forbid")


class InsightResponse(BaseModel):
    name: InsightName
    unit: InsightUnit
    start: date
    end: date
    items: list[InsightRow]

    model_config = ConfigDict(extra="forbid")
