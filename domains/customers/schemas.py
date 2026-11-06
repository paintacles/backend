"""Customer I/O contracts. Passwords only ever travel inward; hashes never
travel outward. Email is validated by shape here, uniqueness at the DB.

Validation failures carry stable codes (shared/validation.py) so the UI can mark the
exact field: invalid_phone, unsupported_country, invalid_postal_code, province_required,
invalid_province, unsupported_currency.
"""

from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from core.config import SUPPORTED_CURRENCIES
from core.security import AgentScope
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
    # Required at sign-up (a delivery needs a recipient, and the welcome email and reviews
    # use them). The profile response keeps them nullable for accounts that predate this.
    first_name: str = Field(..., min_length=1, max_length=120)
    last_name: str = Field(..., min_length=1, max_length=120)
    preferred_currency: str = Field("USD", min_length=3, max_length=3)
    marketing_emails: bool = False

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
    marketing_emails: bool
    email_verified: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OnboardingStatus(BaseModel):
    """What stands between a new account and its first order."""

    has_address: bool
    email_verified: bool
    complete: bool


BIRTHDAY_NOTICE = (
    "We use your birthday month only to give you a reward in that month. "
    "We never ask for the day or the year."
)


class CustomerProfileResponse(CustomerResponse):
    onboarding: OnboardingStatus
    # Month only. `birthday_can_change_after` is when it may next be changed (null: now).
    birthday_month: int | None = None
    birthday_can_change_after: datetime | None = None
    # Show this next to the field, as is: it is the only thing the month is used for.
    birthday_notice: str = BIRTHDAY_NOTICE


class TokenResponse(BaseModel):
    """`token` is the short-lived access token (send it as the Bearer); `refresh_token` renews
    it. Each refresh returns a new refresh token: store it and drop the old one."""

    token: str
    refresh_token: str
    expires_in: int


class AuthResponse(TokenResponse):
    customer: CustomerProfileResponse


class SessionResponse(BaseModel):
    """One signed-in device. `current` marks the one making this request."""

    id: UUID
    device: str | None
    ip_address: str | None
    created_at: datetime
    last_used_at: datetime | None
    current: bool = False


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=20, max_length=200)


class EmailedTokenRequest(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320, pattern=EMAIL_PATTERN)

    model_config = ConfigDict(str_strip_whitespace=True)

    _email = field_validator("email")(_lower)


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    new_password: str = Field(..., min_length=12, max_length=128)


class CustomerUpdate(BaseModel):
    first_name: str | None = Field(None, max_length=120)
    last_name: str | None = Field(None, max_length=120)
    phone: str | None = Field(None, max_length=40)

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    # Omitted fields are skipped; an explicit null is a rejected attempt to clear them.
    # Email has its own confirmed flow and preferences their own route: extra="forbid"
    # makes sending them here an error instead of a silent no-op.
    _phone = field_validator("phone", mode="before")(_phone)


class PreferencesUpdate(BaseModel):
    preferred_currency: str | None = Field(None, min_length=3, max_length=3)
    marketing_emails: bool | None = None
    # 1 to 12. Sending null clears it; leaving it out changes nothing. Once set it can be
    # changed once a year (409 `birthday_locked`), clearing is always allowed.
    birthday_month: int | None = Field(None, ge=1, le=12)

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    _currency = field_validator("preferred_currency", mode="before")(_currency_or_reject)


class EmailPreferencesUpdate(BaseModel):
    """Which optional emails to receive. Only these can be switched: the money trail and the
    account's security messages are always sent, so naming one here is rejected, not ignored."""

    order_updates: bool | None = None
    marketing: bool | None = None
    reviews: bool | None = None
    wishlist_alerts: bool | None = None

    model_config = ConfigDict(extra="forbid")


class EmailPreferencesResponse(BaseModel):
    order_updates: bool
    marketing: bool
    reviews: bool
    wishlist_alerts: bool
    # Categories that cannot be switched off (receipts and refunds; sign-in and password mail).
    always_sent: list[str]


class EmailChangeRequest(BaseModel):
    new_email: str = Field(..., min_length=3, max_length=320, pattern=EMAIL_PATTERN)
    password: str = Field(..., min_length=1, max_length=128)

    model_config = ConfigDict(str_strip_whitespace=True)

    _email = field_validator("new_email")(_lower)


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
    """The first address: the account is set up once it has one (the phone comes with
    registration)."""

    address: AddressCreate


class AgentTokenCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    scopes: list[AgentScope] = Field(default_factory=list)
    max_spend_per_order_minor: int | None = Field(default=None, ge=1)
    max_lifetime_spend_minor: int | None = Field(default=None, ge=1)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)

    @model_validator(mode="after")
    def validate_spend_caps(self) -> Self:
        if (
            self.max_spend_per_order_minor is not None
            and self.max_lifetime_spend_minor is not None
            and self.max_spend_per_order_minor > self.max_lifetime_spend_minor
        ):
            raise ValueError("max_spend_per_order_minor cannot exceed max_lifetime_spend_minor")
        return self


class AgentTokenCreatedResponse(BaseModel):
    id: UUID
    name: str
    token_prefix: str
    token: str
    scopes: list[str]
    max_spend_per_order_minor: int | None
    max_lifetime_spend_minor: int | None
    spent_so_far_minor: int
    expires_at: datetime | None
    created_at: datetime


class AgentTokenResponse(BaseModel):
    id: UUID
    name: str
    token_prefix: str
    scopes: list[str]
    max_spend_per_order_minor: int | None
    max_lifetime_spend_minor: int | None
    spent_so_far_minor: int
    expires_at: datetime | None
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime


class AgentTokenUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    scopes: list[AgentScope] | None = None
    max_spend_per_order_minor: int | None = Field(default=None, ge=1)
    max_lifetime_spend_minor: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_spend_caps(self) -> Self:
        if (
            self.max_spend_per_order_minor is not None
            and self.max_lifetime_spend_minor is not None
            and self.max_spend_per_order_minor > self.max_lifetime_spend_minor
        ):
            raise ValueError("max_spend_per_order_minor cannot exceed max_lifetime_spend_minor")
        return self


class ScopeDescriptor(BaseModel):
    scope: str
    name: str
    description: str
    category: str
    implied_by: list[str]
