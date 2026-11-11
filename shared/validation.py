"""Validation errors the UI can key on.

A Pydantic validator that raises ValueError produces the generic type "value_error".
These raise PydanticCustomError instead, so the 422 envelope carries a stable
`meta.errors[].type` (for example `invalid_phone`, `unsupported_country`) next to the
offending field.
"""

from pydantic_core import PydanticCustomError

MESSAGES = {
    "invalid_phone": "Enter a phone number with country code, for example +14155550100",
    "unsupported_country": "We do not ship to this country",
    "invalid_postal_code": "This postal code is not valid for the selected country",
    "province_required": "A state or province is required for this country",
    "invalid_province": "This state or province is not valid for the selected country",
    "unsupported_currency": "This currency is not supported",
    "choose_product_or_custom": "Choose a product, or ask for a custom design, but not both",
    "custom_notes_too_short": "Describe the design you want in at least 20 characters",
    "kind_needs_custom": "A product kind goes only with a custom design request",
}


def field_error(code: str) -> PydanticCustomError:
    return PydanticCustomError(code, MESSAGES.get(code, code))


def message_for(code: str) -> str:
    return MESSAGES.get(code, code)
