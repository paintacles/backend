"""Admin sign-in and team-management contracts."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from domains.admin.schemas import ReasonedRequest
from domains.customers.schemas import EMAIL_PATTERN

Role = Literal["owner", "admin"]


def _lower(value: str) -> str:
    return value.strip().lower()


class AdminLogin(BaseModel):
    email: str = Field(..., min_length=3, max_length=320, pattern=EMAIL_PATTERN)
    password: str = Field(..., min_length=1, max_length=128)
    code: str = Field(..., min_length=6, max_length=7, description="Authenticator code")

    model_config = ConfigDict(str_strip_whitespace=True)

    _email = field_validator("email")(_lower)


class AdminProfile(BaseModel):
    id: UUID
    email: str
    name: str
    role: str
    status: str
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


class AdminRefresh(BaseModel):
    refresh_token: str = Field(..., min_length=20, max_length=200)


class AcceptInvite(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=14, max_length=128)

    model_config = ConfigDict(str_strip_whitespace=True)


class Enrolment(BaseModel):
    """Add `totp_secret` (or scan `otpauth_uri` as a QR code) in an authenticator app, then sign
    in with the current code: the first valid code switches the account on. Shown once."""

    email: str
    totp_secret: str
    otpauth_uri: str


class MfaSetup(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    password: str = Field(..., min_length=1, max_length=128)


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
