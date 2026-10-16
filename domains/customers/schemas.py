"""Customer I/O contracts. Passwords only ever travel inward; hashes never
travel outward. Email is validated by shape here, uniqueness at the DB.

Validation failures carry stable codes (shared/validation.py) so the UI can mark the
exact field: invalid_phone, unsupported_country, invalid_postal_code, province_required,
invalid_province, unsupported_currency.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from core.config import SUPPORTED_CURRENCIES
from shared import geo
from shared.phone import normalize_phone
from shared.validation import field_error

EMAIL_PATTERN = r"^[^\s@]+@[^\s@]+\.[^\s@]+$"


def _lower(value: str) -> str:
    return value.strip().lower()


def _phone(value: str | None) -> str:
    if value is None:
        raise field_error("invalid_phone")
    try:
        return normalize_phone(value)
    except ValueError:
        raise field_error("invalid_phone") from None


def _currency_or_reject(value: object) -> str:
    if not isinstance(value, str):
        raise field_error("unsupported_currency")
    return _currency(value)


def _currency(value: str) -> str:
    code = value.strip().upper()
    if code not in SUPPORTED_CURRENCIES:
        raise field_error("unsupported_currency")
    return code


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320, pattern=EMAIL_PATTERN)
    password: str = Field(..., min_length=12, max_length=128)
    phone: str = Field(..., max_length=40)
    first_name: str | None = Field(None, max_length=120)
    last_name: str | None = Field(None, max_length=120)
    preferred_currency: str = Field("USD", min_length=3, max_length=3)

    model_config = ConfigDict(str_strip_whitespace=True)

    _email = field_validator("email")(_lower)
    _phone = field_validator("phone", mode="before")(_phone)
    _currency = field_validator("preferred_currency")(_currency)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320, pattern=EMAIL_PATTERN)
    password: str = Field(..., min_length=1, max_length=128)

    model_config = ConfigDict(str_strip_whitespace=True)

    _email = field_validator("email")(_lower)


class CustomerResponse(BaseModel):
    id: UUID
    email: str
    first_name: str | None
    last_name: str | None
    phone: str | None
    preferred_currency: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OnboardingStatus(BaseModel):
    has_phone: bool
    has_address: bool
    complete: bool


class CustomerProfileResponse(CustomerResponse):
    onboarding: OnboardingStatus


class AuthResponse(BaseModel):
    customer: CustomerProfileResponse
    token: str


class CustomerUpdate(BaseModel):
    first_name: str | None = Field(None, max_length=120)
    last_name: str | None = Field(None, max_length=120)
    phone: str | None = Field(None, max_length=40)
    email: str | None = Field(None, min_length=3, max_length=320, pattern=EMAIL_PATTERN)
    preferred_currency: str | None = Field(None, min_length=3, max_length=3)

    model_config = ConfigDict(str_strip_whitespace=True)

    # Omitted fields are skipped; an explicit null is a rejected attempt to clear them.
    _email = field_validator("email", mode="before")(
        lambda value: _lower(value) if isinstance(value, str) else value
    )
    _phone = field_validator("phone", mode="before")(_phone)
    _currency = field_validator("preferred_currency", mode="before")(_currency_or_reject)


class PasswordChange(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=12, max_length=128)


class AddressCreate(BaseModel):
    label: str | None = Field(None, max_length=60)
    first_name: str = Field(..., min_length=1, max_length=120)
    last_name: str = Field(..., min_length=1, max_length=120)
    line1: str = Field(..., min_length=1, max_length=255)
    line2: str | None = Field(None, max_length=255)
    city: str = Field(..., min_length=1, max_length=120)
    # country first: the province and postal code rules depend on it
    country: str = Field(..., min_length=2, max_length=3)
    province: str | None = Field(None, max_length=120)
    postal_code: str = Field("", max_length=20)
    phone: str | None = Field(None, max_length=40)
    is_default: bool = False

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("country", mode="before")
    @classmethod
    def _country(cls, value: object) -> str:
        try:
            return geo.normalize_country(str(value))
        except ValueError:
            raise field_error("unsupported_country") from None

    @field_validator("province")
    @classmethod
    def _province(cls, value: str | None, info: ValidationInfo) -> str | None:
        country = info.data.get("country")
        if country is None:
            return value
        try:
            return geo.validate_province(country, value)
        except ValueError as exc:
            raise field_error(str(exc)) from None

    @field_validator("postal_code")
    @classmethod
    def _postal(cls, value: str, info: ValidationInfo) -> str:
        country = info.data.get("country")
        if country is None:
            return value
        try:
            return geo.validate_postal(country, value)
        except ValueError as exc:
            raise field_error(str(exc)) from None

    @field_validator("phone", mode="before")
    @classmethod
    def _addr_phone(cls, value: str | None) -> str | None:
        return None if value in (None, "") else _phone(value)


class AddressUpdate(BaseModel):
    label: str | None = Field(None, max_length=60)
    first_name: str | None = Field(None, min_length=1, max_length=120)
    last_name: str | None = Field(None, min_length=1, max_length=120)
    line1: str | None = Field(None, min_length=1, max_length=255)
    line2: str | None = Field(None, max_length=255)
    city: str | None = Field(None, min_length=1, max_length=120)
    province: str | None = Field(None, max_length=120)
    postal_code: str | None = Field(None, max_length=20)
    country: str | None = Field(None, min_length=2, max_length=3)
    phone: str | None = Field(None, max_length=40)
    is_default: bool | None = None

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("country", mode="before")
    @classmethod
    def _country(cls, value: object) -> str | None:
        if value is None:
            return None
        try:
            return geo.normalize_country(str(value))
        except ValueError:
            raise field_error("unsupported_country") from None

    @field_validator("phone", mode="before")
    @classmethod
    def _addr_phone(cls, value: str | None) -> str | None:
        return None if value in (None, "") else _phone(value)


class AddressResponse(BaseModel):
    id: UUID
    customer_id: UUID
    label: str | None
    first_name: str
    last_name: str
    line1: str
    line2: str | None
    city: str
    province: str | None
    postal_code: str
    country: str
    phone: str | None
    is_default: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OnboardingRequest(BaseModel):
    """Phone and first address in one call: the account is not set up until both exist."""

    phone: str = Field(..., max_length=40)
    address: AddressCreate

    _phone = field_validator("phone", mode="before")(_phone)
