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
    MfaBegin,
    MfaConfirm,
    MfaDisable,
    ResetPassword,
)
from domains.admin.deps import current_admin
from domains.admin.errors import (
    AdminExistsError,
    AdminInvalidCredentialsError,
    AdminLockedError,
    AdminMfaAlreadyEnabledError,
    AdminMfaNotEnabledError,
    AdminMfaNotStartedError,
    AdminMfaRequiredError,
    InvalidAdminRefreshError,
    InvalidAdminTokenError,
)
from domains.admin.models import Admin
from shared.useragent import device_label

router = APIRouter(
    prefix="/admin/auth", tags=["admin-auth"], dependencies=[Depends(admin_network_guard)]
)


def _client(request: Request) -> auth_service.ClientInfo:
    """Extract client device label and IP address from incoming request.

    :param request: FastAPI HTTP request.
    :return: Populated ClientInfo instance.
    """
    return auth_service.ClientInfo(
        device=device_label(request.headers.get("user-agent")), ip=client_ip(request)
    )


def _invalid_link() -> AppError:
    """Build standard 400 AppError for invalid or expired tokens.

    :return: AppError with 400 Bad Request.
    """
    return AppError(
        status.HTTP_400_BAD_REQUEST,
        "invalid_or_expired_token",
        "This link is invalid, already used or expired. Ask an owner for a new one.",
    )


def _bad_credentials() -> AppError:
    """Build standard 401 AppError for authentication failures.

    :return: AppError with 401 Unauthorized.
    """
    return AppError(
        status.HTTP_401_UNAUTHORIZED,
        "invalid_credentials",
        "Wrong email, password or authenticator code",
    )


def _locked(exc: AdminLockedError) -> AppError:
    """Build 429 AppError for locked admin accounts.

    :param exc: Raised AdminLockedError instance.
    :return: AppError with 429 Too Many Requests and retry header metadata.
    """
    return AppError(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "too_many_attempts",
        str(exc),
        meta={"retry_after_seconds": exc.retry_after_seconds},
    )


def _mfa_state(code: str, message: str) -> AppError:
    """Build 409 AppError for conflicting MFA state transitions.

    :param code: Machine-readable error code string.
    :param message: Human-readable error message string.
    :return: AppError with 409 Conflict.
    """
    return AppError(status.HTTP_409_CONFLICT, code, message)


def _enrolment(e: auth_service.Enrolment) -> Enrolment:
    """Convert service enrolment data to public Enrolment schema.

    :param e: Service-level Enrolment object.
    :return: Schema Enrolment response model.
    """
    return Enrolment(email=e.email, totp_secret=e.totp_secret, otpauth_uri=e.otpauth_uri)


@router.post("/login", response_model=AdminAuthResponse)
@limit("auth")
async def login(
    request: Request, body: AdminLogin, db: AsyncSession = Depends(get_db)
) -> AdminAuthResponse:
    """Password, plus the current authenticator code (or an unused backup code) when the
    authenticator is on. Sent without a code for such an admin, a right password answers
    `401 mfa_required` so the console can ask for the code as a second step."""
    try:
        result = await auth_service.login(
            db, body.email, body.password, body.code, _client(request)
        )
    except AdminMfaRequiredError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED,
            "mfa_required",
            "Enter the code from your authenticator app, or a backup code",
        ) from None
    except AdminInvalidCredentialsError:
        raise _bad_credentials() from None
    return AdminAuthResponse(
        token=result.tokens.access_token,
        refresh_token=result.tokens.refresh_token,
        expires_in=result.tokens.expires_in,
        admin=AdminProfile.model_validate(result.admin),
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
    """Return profile details for the currently authenticated admin account."""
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


@router.post("/accept-invite", response_model=AdminProfile, status_code=201)
@limit("auth")
async def accept_invite(
    request: Request, body: AcceptInvite, db: AsyncSession = Depends(get_db)
) -> AdminProfile:
    """Spend an invitation: choose a name and password, then sign in with them. The
    authenticator is optional, switched on later from the profile."""
    _ = request
    try:
        return AdminProfile.model_validate(
            await auth_service.accept_invite(db, body.token, body.name, body.password)
        )
    except InvalidAdminTokenError:
        raise _invalid_link() from None
    except AdminExistsError:
        raise AppError(
            status.HTTP_409_CONFLICT, "admin_exists", "That email already has an admin account"
        ) from None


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
    except AdminMfaNotEnabledError:
        raise _mfa_state(
            "mfa_not_enabled", "The authenticator is off: there are no backup codes"
        ) from None
    except AdminInvalidCredentialsError:
        raise _bad_credentials() from None
    except AdminLockedError as exc:
        raise _locked(exc) from None
    return BackupCodes(backup_codes=codes)


@router.post("/mfa/enrol", response_model=Enrolment)
@limit("auth")
async def begin_mfa(
    request: Request,
    body: MfaBegin,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> Enrolment:
    """Start switching the authenticator on. The secret is shown once and is not asked for at
    sign-in until `/mfa/confirm` proves a code from it."""
    _ = request
    try:
        return _enrolment(await auth_service.begin_mfa(db, admin, body.password))
    except AdminMfaAlreadyEnabledError:
        raise _mfa_state(
            "mfa_already_enabled", "The authenticator is already on: switch it off first"
        ) from None
    except AdminInvalidCredentialsError:
        raise _bad_credentials() from None
    except AdminLockedError as exc:
        raise _locked(exc) from None


@router.post("/mfa/confirm", response_model=BackupCodes)
@limit("auth")
async def confirm_mfa(
    request: Request,
    body: MfaConfirm,
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> BackupCodes:
    """Prove a code from the new authenticator: it is on from now, and sign-in asks for a code.
    Returns the backup codes (shown once)."""
    _ = request
    try:
        codes = await auth_service.confirm_mfa(db, admin, body.code)
    except AdminMfaAlreadyEnabledError:
        raise _mfa_state("mfa_already_enabled", "The authenticator is already on") from None
    except AdminMfaNotStartedError:
        raise _mfa_state(
            "mfa_not_started", "Start the authenticator setup before confirming it"
        ) from None
    except AdminInvalidCredentialsError:
        raise _bad_credentials() from None
    except AdminLockedError as exc:
        raise _locked(exc) from None
    return BackupCodes(backup_codes=codes)


@router.post("/mfa/disable", status_code=204)
@limit("auth")
async def disable_mfa(
    request: Request,
    body: MfaDisable,
    payload: TokenPayload = Depends(require_admin),
    admin: Admin = Depends(current_admin),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Switch the authenticator off (password plus a code or backup code). Backup codes are
    deleted and your other sessions end; this one stays."""
    _ = request
    try:
        await auth_service.disable_mfa(
            db,
            admin,
            body.password,
            body.code,
            UUID(payload.sid) if payload.sid else None,
        )
    except AdminMfaNotEnabledError:
        raise _mfa_state("mfa_not_enabled", "The authenticator is already off") from None
    except AdminInvalidCredentialsError:
        raise _bad_credentials() from None
    except AdminLockedError as exc:
        raise _locked(exc) from None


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
