"""Admin sign-in and team-management contracts."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from domains.admin.schemas import ReasonedRequest
from domains.customers.schemas import EMAIL_PATTERN

Role = Literal["owner", "admin"]


def _lower(value: str) -> str:
    """Normalize a string by stripping surrounding whitespace and converting to lowercase.

    :param value: Raw string input.
    :return: Stripped and lowercased string.
    """
    return value.strip().lower()


class AdminLogin(BaseModel):
    email: str = Field(..., min_length=3, max_length=320, pattern=EMAIL_PATTERN)
    password: str = Field(..., min_length=1, max_length=128)
    code: str | None = Field(
        None,
        min_length=6,
        max_length=16,
        description="Only for an admin with the authenticator on: the current authenticator "
        "code, or one of their single-use backup codes",
    )

    model_config = ConfigDict(str_strip_whitespace=True)

    _email = field_validator("email")(_lower)


class AdminProfile(BaseModel):
    id: UUID
    email: str
    name: str
    role: str
    status: str
    mfa_enabled: bool = Field(
        description="The authenticator is on: sign-in asks for a code as well as the password"
    )
    last_login_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminTokens(BaseModel):
    """`token` is the short-lived access token (Bearer); `refresh_token` renews it and rotates
    on every use, exactly as for customers."""

    token: str
    refresh_token: str
    expires_in: int


class AdminAuthResponse(AdminTokens):
    admin: AdminProfile
    backup_codes_remaining: int = Field(
        0, description="Unused backup codes left (always 0 while the authenticator is off)"
    )


class BackupCodesRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)
    code: str = Field(..., min_length=6, max_length=7, description="Current authenticator code")


class BackupCodes(BaseModel):
    backup_codes: list[str]


class AdminSessionResponse(BaseModel):
    """One signed-in device. `current` marks the one making this request."""

    id: UUID
    device: str | None
    ip_address: str | None
    created_at: datetime
    last_used_at: datetime | None
    current: bool = False


class AdminRefresh(BaseModel):
    refresh_token: str = Field(..., min_length=20, max_length=200)


class AcceptInvite(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=14, max_length=128)

    model_config = ConfigDict(str_strip_whitespace=True)


class Enrolment(BaseModel):
    """Add `totp_secret` (or scan `otpauth_uri` as a QR code) in an authenticator app, then
    confirm with the current code: the authenticator is on only from that moment. Shown once."""

    email: str
    totp_secret: str
    otpauth_uri: str


class MfaBegin(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


class MfaConfirm(BaseModel):
    code: str = Field(
        ..., min_length=6, max_length=7, description="Current code from the new authenticator"
    )


class MfaDisable(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)
    code: str = Field(
        ...,
        min_length=6,
        max_length=16,
        description="Current authenticator code, or one of your single-use backup codes",
    )


class ForgotPassword(BaseModel):
    email: str = Field(..., min_length=3, max_length=320, pattern=EMAIL_PATTERN)

    model_config = ConfigDict(str_strip_whitespace=True)

    _email = field_validator("email")(_lower)


class ResetPassword(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    new_password: str = Field(..., min_length=14, max_length=128)


class ChangePassword(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=14, max_length=128)


class InviteRequest(ReasonedRequest):
    email: str = Field(..., min_length=3, max_length=320, pattern=EMAIL_PATTERN)
    role: Role = "admin"

    _email = field_validator("email")(_lower)


class InviteResponse(BaseModel):
    id: UUID
    email: str
    role: str | None
    expires_at: datetime
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RoleChange(ReasonedRequest):
    role: Role


class AuditEntry(BaseModel):
    id: UUID
    admin_id: UUID | None
    admin_email: str
    action: str
    target_type: str | None
    target_id: str | None
    meta: dict
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
