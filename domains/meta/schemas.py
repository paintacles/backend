"""Response shapes for the public reference data."""

from pydantic import BaseModel


class CountryResponse(BaseModel):
    """A country we ship to, with the rules the address form follows (the server validates
    against the same registry)."""

    code: str  # ISO 3166 alpha-2
    name: str
    postal_required: bool
    postal_pattern: str | None  # regular expression the postal code must match, when there is one
    postal_example: str | None
    province_required: bool
    provinces: list[str]  # the allowed values when `province_required`, else empty


class CurrencyResponse(BaseModel):
    code: str  # ISO 4217
    symbol: str
    exponent: int  # decimal places: 2 means 4999 minor units is 49.99
    # False when the admin-set exchange rate is missing or stale: listed, but prices cannot be shown.
    available: bool
