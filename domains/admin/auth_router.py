"""Admin sign-in routes (public, tightly rate-limited) and the signed-in admin's own account."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.admin_network import admin_network_guard
from core.db import get_db
from core.dependencies import require_admin
from core.errors import AppError
from core.rate_limit import client_ip, limit
from core.security import TokenPayload
from domains.admin import auth_service
from domains.admin.auth_schemas import (
    AcceptInvite,
    AdminAuthResponse,
    AdminLogin,
    AdminProfile,
    AdminRefresh,
    AdminSessionResponse,
    AdminTokens,
    BackupCodes,
    BackupCodesRequest,
    ChangePassword,
    Enrolment,
    ForgotPassword,
    MfaSetup,
    ResetPassword,
)
from domains.admin.deps import current_admin
from domains.admin.errors import (
    AdminExistsError,
    AdminInvalidCredentialsError,
    AdminLockedError,
    InvalidAdminRefreshError,
    InvalidAdminTokenError,
)
from domains.admin.models import Admin
from shared.useragent import device_label

router = APIRouter(
    prefix="/admin/auth", tags=["admin-auth"], dependencies=[Depends(admin_network_guard)]
)


def _client(request: Request) -> auth_service.ClientInfo:
    return auth_service.ClientInfo(
        device=device_label(request.headers.get("user-agent")), ip=client_ip(request)
    )


def _invalid_link() -> AppError:
    return AppError(
        status.HTTP_400_BAD_REQUEST,
        "invalid_or_expired_token",
        "This link is invalid, already used or expired. Ask an owner for a new one.",
    )


def _bad_credentials() -> AppError:
    return AppError(
        status.HTTP_401_UNAUTHORIZED,
        "invalid_credentials",
        "Wrong email, password or authenticator code",
    )


def _locked(exc: AdminLockedError) -> AppError:
    return AppError(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "too_many_attempts",
        str(exc),
        meta={"retry_after_seconds": exc.retry_after_seconds},
    )


def _enrolment(e: auth_service.Enrolment) -> Enrolment:
    return Enrolment(email=e.email, totp_secret=e.totp_secret, otpauth_uri=e.otpauth_uri)


@router.post("/login", response_model=AdminAuthResponse)
@limit("auth")
async def login(
    request: Request, body: AdminLogin, db: AsyncSession = Depends(get_db)
) -> AdminAuthResponse:
    """Password plus the current authenticator code (or an unused backup code), in one call."""
    try:
        result = await auth_service.login(
            db, body.email, body.password, body.code, _client(request)
        )
    except AdminInvalidCredentialsError:
        raise _bad_credentials() from None
    return AdminAuthResponse(
        token=result.tokens.access_token,
        refresh_token=result.tokens.refresh_token,
        expires_in=result.tokens.expires_in,
        admin=AdminProfile.model_validate(result.admin),
        backup_codes=result.backup_codes,
        backup_codes_remaining=result.backup_codes_remaining,
    )


@router.post("/refresh", response_model=AdminTokens)
@limit("auth")
async def refresh(
    request: Request, body: AdminRefresh, db: AsyncSession = Depends(get_db)
) -> AdminTokens:
    try:
        tokens = await auth_service.refresh_session(db, body.refresh_token, _client(request))
    except InvalidAdminRefreshError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "invalid_refresh_token", "Sign in again"
        ) from None
    return AdminTokens(
        token=tokens.access_token, refresh_token=tokens.refresh_token, expires_in=tokens.expires_in
    )


@router.get("/me", response_model=AdminProfile)
@limit("default")
async def me(request: Request, admin: Admin = Depends(current_admin)) -> AdminProfile:
    _ = request
    return AdminProfile.model_validate(admin)


@router.post("/logout", status_code=204)
@limit("default")
async def logout(
    request: Request,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    await auth_service.end_session(db, UUID(payload.sub), UUID(payload.sid or ""))


@router.post("/logout-all", status_code=204)
@limit("default")
async def logout_all(
    request: Request,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    await auth_service.end_all_sessions(db, UUID(payload.sub))


@router.post("/accept-invite", response_model=Enrolment, status_code=201)
@limit("auth")
async def accept_invite(
    request: Request, body: AcceptInvite, db: AsyncSession = Depends(get_db)
) -> Enrolment:
    """Spend an invitation: choose a name and password. The response carries the authenticator
    secret (shown once); sign in with the first code to finish."""
    _ = request
    try:
        return _enrolment(
            await auth_service.accept_invite(db, body.token, body.name, body.password)
        )
    except InvalidAdminTokenError:
        raise _invalid_link() from None
    except AdminExistsError:
        raise AppError(
            status.HTTP_409_CONFLICT, "admin_exists", "That email already has an admin account"
        ) from None


@router.post("/mfa-setup", response_model=Enrolment)
@limit("auth")
async def mfa_setup(
    request: Request, body: MfaSetup, db: AsyncSession = Depends(get_db)
) -> Enrolment:
    """After an owner reset the authenticator: the emailed link plus the password give a new
    secret (shown once)."""
    _ = request
    try:
        return _enrolment(await auth_service.mfa_setup(db, body.token, body.password))
    except InvalidAdminTokenError:
        raise _invalid_link() from None
    except AdminInvalidCredentialsError:
        raise _bad_credentials() from None
    except AdminLockedError as exc:
        raise _locked(exc) from None


@router.post("/password/forgot", status_code=204)
@limit("auth")
async def forgot_password(
    request: Request, body: ForgotPassword, db: AsyncSession = Depends(get_db)
) -> None:
    """Always 204, whether or not the address is an admin."""
    _ = request
    await auth_service.forgot_password(db, body.email)


@router.post("/password/reset", status_code=204)
@limit("auth")
async def reset_password(
    request: Request, body: ResetPassword, db: AsyncSession = Depends(get_db)
) -> None:
    _ = request
    try:
        await auth_service.reset_password(db, body.token, body.new_password)
    except InvalidAdminTokenError:
        raise _invalid_link() from None


@router.post("/password", status_code=204)
@limit("auth")
async def change_password(
    request: Request,
    body: ChangePassword,
    payload: TokenPayload = Depends(require_admin),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Change your own password; your other sessions end, this one stays."""
    _ = request
    try:
        await auth_service.change_password(
            db,
            admin,
            body.current_password,
            body.new_password,
            UUID(payload.sid) if payload.sid else None,
        )
    except AdminInvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Current password is wrong"
        ) from None
    except AdminLockedError as exc:
        raise _locked(exc) from None


@router.post("/backup-codes", response_model=BackupCodes)
@limit("auth")
async def backup_codes(
    request: Request,
    body: BackupCodesRequest,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> BackupCodes:
    """A new set of single-use recovery codes (the old ones stop working). Shown once."""
    _ = request
    try:
        codes = await auth_service.regenerate_backup_codes(db, admin, body.password, body.code)
    except AdminInvalidCredentialsError:
        raise _bad_credentials() from None
    except AdminLockedError as exc:
        raise _locked(exc) from None
    return BackupCodes(backup_codes=codes)


@router.get("/sessions", response_model=list[AdminSessionResponse])
@limit("default")
async def list_sessions(
    request: Request,
    payload: TokenPayload = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[AdminSessionResponse]:
    """Where you are signed in, most recently used first."""
    _ = request
    rows = await auth_service.list_sessions(db, UUID(payload.sub))
    return [
        AdminSessionResponse(
            id=r.id,
            device=r.device,
            ip_address=r.ip_address,
            created_at=r.created_at,
            last_used_at=r.last_used_at,
            current=str(r.id) == payload.sid,
        )
        for r in rows
    ]


@router.delete("/sessions/{session_id}", status_code=204)
@limit("default")
async def revoke_session(
    request: Request,
    session_id: UUID,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Sign one device out at once. Revoking the current one is a logout."""
    _ = request
    if not await auth_service.revoke_device(db, admin, session_id):
        raise AppError(status.HTTP_404_NOT_FOUND, "session_not_found", "Session not found")
