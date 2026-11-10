"""Customer routes. Register/login are public and tightly rate-limited;
everything else requires a customer token, and every address lookup is
owner-scoped (cross-owner reads 404, never 403-with-oracle).
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_customer
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import client_ip, limit
from core.security import TokenPayload
from domains.customers import account_service, service
from domains.customers.errors import (
    AccountLockedError,
    AddressInvalidError,
    AddressNotFoundError,
    AgentTokenNotFoundError,
    BirthdayLockedError,
    EmailTakenError,
    EmailUnchangedError,
    InvalidCredentialsError,
    InvalidEmailedTokenError,
    InvalidRefreshTokenError,
    ResendTooSoonError,
)
from domains.customers.models import Customer
from domains.customers.schemas import (
    AddressCreate,
    AddressResponse,
    AddressUpdate,
    AgentTokenCreate,
    AgentTokenCreatedResponse,
    AgentTokenResponse,
    AgentTokenUpdate,
    AuthResponse,
    CustomerProfileResponse,
    CustomerUpdate,
    EmailChangeRequest,
    EmailedTokenRequest,
    EmailPreferencesResponse,
    EmailPreferencesUpdate,
    ForgotPasswordRequest,
    LoginRequest,
    OnboardingRequest,
    PasswordChange,
    PreferencesUpdate,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    ScopeDescriptor,
    SessionResponse,
    TokenResponse,
)
from shared.useragent import device_label
from shared.validation import message_for

router = APIRouter(prefix="/customers", tags=["customers"])


async def _profile(db: AsyncSession, customer: Customer) -> CustomerProfileResponse:
    """The account plus where its setup stands (phone and first address)."""
    base = CustomerProfileResponse.model_validate(
        {
            **{
                k: getattr(customer, k)
                for k in (
                    "id",
                    "email",
                    "first_name",
                    "last_name",
                    "phone",
                    "preferred_currency",
                    "marketing_emails",
                    "email_verified",
                    "created_at",
                    "updated_at",
                )
            },
            "onboarding": await service.onboarding_status(db, customer),
            "birthday_month": customer.birthday_month,
            "birthday_can_change_after": service.birthday_can_change_after(customer),
        }
    )
    return base


def _client(request: Request) -> account_service.ClientInfo:
    return account_service.ClientInfo(
        device=device_label(request.headers.get("user-agent")), ip=client_ip(request)
    )


def _auth(profile: CustomerProfileResponse, tokens: account_service.Tokens) -> AuthResponse:
    return AuthResponse(
        customer=profile,
        token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_in=tokens.expires_in,
    )


def _address_error(exc: AddressInvalidError) -> AppError:
    prefix = {"postal_code": "postal_code", "province": "province"}[exc.field]
    return AppError(
        status.HTTP_422_UNPROCESSABLE_CONTENT, exc.code, message_for(exc.code), field=prefix
    )


@router.post("/register", response_model=AuthResponse, status_code=201)
@limit("auth")
async def register(
    request: Request,
    body: RegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    try:
        customer, tokens = await service.register(db, body, _client(request))
    except EmailTakenError:
        raise AppError(
            status.HTTP_409_CONFLICT, "email_taken", "Email already registered"
        ) from None
    return _auth(await _profile(db, customer), tokens)


@router.post("/login", response_model=AuthResponse)
@limit("auth")
async def login(
    request: Request,
    body: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    try:
        customer, tokens = await service.login(db, body.email, body.password, _client(request))
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Invalid email or password"
        ) from None
    return _auth(await _profile(db, customer), tokens)


def _invalid_emailed_token() -> AppError:
    return AppError(
        status.HTTP_400_BAD_REQUEST,
        "invalid_or_expired_token",
        "This link is invalid, already used or expired. Ask for a new one.",
    )


@router.post("/refresh", response_model=TokenResponse)
@limit("auth")
async def refresh(
    request: Request,
    body: RefreshRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Trade the refresh token for a new access token and a new refresh token."""
    try:
        tokens = await account_service.refresh_session(db, body.refresh_token, _client(request))
    except InvalidRefreshTokenError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "invalid_refresh_token", "Sign in again"
        ) from None
    return TokenResponse(
        token=tokens.access_token, refresh_token=tokens.refresh_token, expires_in=tokens.expires_in
    )


@router.post("/logout", status_code=204)
@limit("default")
async def logout(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> None:
    """End this session: its access and refresh tokens stop working at once."""
    _ = request
    await account_service.end_session(db, UUID(payload.sub), UUID(payload.sid or ""))


@router.get("/me/sessions", response_model=list[SessionResponse])
@limit("default")
async def list_sessions(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> list[SessionResponse]:
    """The devices signed in to this account, most recently used first."""
    _ = request
    rows = await account_service.list_sessions(db, UUID(payload.sub))
    return [
        SessionResponse(
            id=r.id,
            device=r.device,
            ip_address=r.ip_address,
            created_at=r.created_at,
            last_used_at=r.last_used_at,
            current=str(r.id) == payload.sid,
        )
        for r in rows
    ]


@router.delete("/me/sessions/{session_id}", status_code=204)
@limit("default")
async def revoke_session(
    request: Request,
    session_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Sign one device out; its tokens stop working at once. Revoking the current one is a logout."""
    _ = request
    if not await account_service.revoke_device(db, UUID(payload.sub), session_id):
        raise AppError(status.HTTP_404_NOT_FOUND, "session_not_found", "Session not found")


@router.delete("/me/sessions", status_code=204)
@limit("default")
async def revoke_other_sessions(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Sign out every device except this one."""
    _ = request
    await account_service.end_other_sessions(
        db, UUID(payload.sub), UUID(payload.sid) if payload.sid else None, "devices_revoked"
    )


@router.post("/logout-all", status_code=204)
@limit("default")
async def logout_all(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> None:
    """End every session of this account, including this one."""
    _ = request
    await account_service.end_all_sessions(db, UUID(payload.sub))


@router.post("/verify-email", status_code=204)
@limit("auth")
async def verify_email(
    request: Request,
    body: EmailedTokenRequest,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Spend the link from the confirmation email. No sign-in needed: it may be opened on
    another device."""
    _ = request
    try:
        await account_service.verify_email(db, body.token)
    except InvalidEmailedTokenError:
        raise _invalid_emailed_token() from None


@router.post("/me/verify-email/resend", status_code=204)
@limit("auth")
async def resend_verification(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        customer = await service.get_profile(db, UUID(payload.sub))
        await account_service.resend_email_verification(db, customer)
    except ResendTooSoonError as exc:
        raise AppError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "resend_too_soon",
            str(exc),
            meta={"retry_after_seconds": exc.retry_after_seconds},
        ) from None
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_gone", "Account no longer exists"
        ) from None


@router.post("/password/forgot", status_code=204)
@limit("auth")
async def forgot_password(
    request: Request,
    body: ForgotPasswordRequest,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Always 204, whether or not the address has an account."""
    _ = request
    await account_service.forgot_password(db, body.email)


@router.post("/password/reset", status_code=204)
@limit("auth")
async def reset_password(
    request: Request,
    body: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Choose a new password with the emailed token. Every session is signed out."""
    _ = request
    try:
        await account_service.reset_password(db, body.token, body.new_password)
    except InvalidEmailedTokenError:
        raise _invalid_emailed_token() from None


@router.get("/me", response_model=CustomerProfileResponse)
@limit("default")
async def get_me(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CustomerProfileResponse:
    _ = request
    try:
        return await _profile(db, await service.get_profile(db, UUID(payload.sub)))
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_gone", "Account no longer exists"
        ) from None


@router.patch("/me", response_model=CustomerProfileResponse)
@limit("default")
async def update_me(
    request: Request,
    body: CustomerUpdate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CustomerProfileResponse:
    _ = request
    try:
        return await _profile(db, await service.update_profile(db, UUID(payload.sub), body))
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_gone", "Account no longer exists"
        ) from None


@router.patch("/me/preferences", response_model=CustomerProfileResponse)
@limit("default")
async def update_preferences(
    request: Request,
    body: PreferencesUpdate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CustomerProfileResponse:
    """Currency used when a request names none, the promotional-email opt-in and the birthday
    month (used only for a reward in that month; once set it changes once a year)."""
    _ = request
    try:
        customer = await service.update_preferences(db, UUID(payload.sub), body)
    except BirthdayLockedError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "birthday_locked",
            "Your birthday month can be changed once a year.",
            field="birthday_month",
            meta={"can_change_after": exc.can_change_after.isoformat()},
        ) from exc
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_gone", "Account no longer exists"
        ) from None
    return await _profile(db, customer)


@router.get("/me/email-preferences", response_model=EmailPreferencesResponse)
@limit("default")
async def get_email_preferences(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> EmailPreferencesResponse:
    """Which optional emails this account receives, and which are always sent."""
    _ = request
    try:
        return EmailPreferencesResponse(
            **await service.get_email_preferences(db, UUID(payload.sub))
        )
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_gone", "Account no longer exists"
        ) from None


@router.patch("/me/email-preferences", response_model=EmailPreferencesResponse)
@limit("default")
async def update_email_preferences(
    request: Request,
    body: EmailPreferencesUpdate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> EmailPreferencesResponse:
    """Switch optional emails on or off. Order and account messages cannot be switched off."""
    _ = request
    try:
        return EmailPreferencesResponse(
            **await service.update_email_preferences(db, UUID(payload.sub), body)
        )
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_gone", "Account no longer exists"
        ) from None


def _locked(exc: AccountLockedError) -> AppError:
    return AppError(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "too_many_attempts",
        str(exc),
        meta={"retry_after_seconds": exc.retry_after_seconds},
    )


@router.post("/me/email", status_code=202)
@limit("auth")
async def request_email_change(
    request: Request,
    body: EmailChangeRequest,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Ask to change the email. Needs the current password; the address only changes once the
    link sent to the NEW address is opened (see confirm-email-change)."""
    _ = request
    try:
        customer = await service.get_profile(db, UUID(payload.sub))
        await account_service.request_email_change(db, customer, body.new_email, body.password)
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Password is wrong"
        ) from None
    except AccountLockedError as exc:
        raise _locked(exc) from None
    except EmailTakenError:
        raise AppError(
            status.HTTP_409_CONFLICT, "email_taken", "Email already registered", field="new_email"
        ) from None
    except EmailUnchangedError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "email_unchanged", str(exc), field="new_email"
        ) from None
    except ResendTooSoonError as exc:
        raise AppError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "resend_too_soon",
            str(exc),
            meta={"retry_after_seconds": exc.retry_after_seconds},
        ) from None
    return {"pending_email": body.new_email}


@router.post("/confirm-email-change", response_model=CustomerProfileResponse)
@limit("auth")
async def confirm_email_change(
    request: Request,
    body: EmailedTokenRequest,
    db: AsyncSession = Depends(get_db),
) -> CustomerProfileResponse:
    """Spend the link sent to the new address; the account's email changes now."""
    _ = request
    try:
        customer = await account_service.confirm_email_change(db, body.token)
    except InvalidEmailedTokenError:
        raise _invalid_emailed_token() from None
    except EmailTakenError:
        raise AppError(
            status.HTTP_409_CONFLICT, "email_taken", "That email is now used by another account"
        ) from None
    return await _profile(db, customer)


@router.post("/me/password", status_code=204)
@limit("auth")
async def change_password(
    request: Request,
    body: PasswordChange,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.change_password(
            db, UUID(payload.sub), body, UUID(payload.sid) if payload.sid else None
        )
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Current password is wrong"
        ) from None
    except AccountLockedError as exc:
        raise _locked(exc) from None


@router.post("/me/onboarding", response_model=CustomerProfileResponse)
@limit("default")
async def complete_onboarding(
    request: Request,
    body: OnboardingRequest,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CustomerProfileResponse:
    """The first (default) address; safe to repeat."""
    _ = request
    try:
        customer = await service.complete_onboarding(db, UUID(payload.sub), body)
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_gone", "Account no longer exists"
        ) from None
    return await _profile(db, customer)


@router.post("/me/addresses", response_model=AddressResponse, status_code=201)
@limit("default")
async def create_address(
    request: Request,
    body: AddressCreate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> AddressResponse:
    _ = request
    return await service.create_address(db, UUID(payload.sub), body)


@router.get("/me/addresses", response_model=PaginatedResponse[AddressResponse])
@limit("default")
async def list_addresses(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    params: PaginationParams = Depends(pagination),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AddressResponse]:
    _ = request
    items, total = await service.list_addresses(
        db, UUID(payload.sub), params.page, params.page_size
    )
    return PaginatedResponse.build(items, total, params)


@router.patch("/me/addresses/{address_id}", response_model=AddressResponse)
@limit("default")
async def update_address(
    request: Request,
    address_id: UUID,
    body: AddressUpdate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> AddressResponse:
    _ = request
    try:
        return await service.update_address(db, UUID(payload.sub), address_id, body)
    except AddressNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "address_not_found", str(exc)) from exc
    except AddressInvalidError as exc:
        raise _address_error(exc) from exc


@router.delete("/me/addresses/{address_id}", status_code=204)
@limit("default")
async def delete_address(
    request: Request,
    address_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.delete_address(db, UUID(payload.sub), address_id)
    except AddressNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "address_not_found", str(exc)) from exc


@router.post(
    "/agent-tokens", response_model=AgentTokenCreatedResponse, status_code=status.HTTP_201_CREATED
)
@limit("default")
async def create_agent_token(
    request: Request,
    body: AgentTokenCreate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> AgentTokenCreatedResponse:
    _ = request
    token, plaintext = await service.create_agent_token(db, UUID(payload.sub), body)
    return AgentTokenCreatedResponse(
        id=token.id,
        name=token.name,
        token_prefix=token.token_prefix,
        token=plaintext,
        scopes=token.scopes,
        max_spend_per_order_minor=token.max_spend_per_order_minor,
        max_lifetime_spend_minor=token.max_lifetime_spend_minor,
        spent_so_far_minor=token.spent_so_far_minor,
        expires_at=token.expires_at,
        created_at=token.created_at,
    )


@router.get("/agent-tokens/scopes", response_model=list[ScopeDescriptor])
@limit("default")
async def list_agent_scopes(
    request: Request,
) -> list[ScopeDescriptor]:
    """Return all available agent scopes, short descriptions, categories, and implied prerequisites."""
    _ = request
    return service.list_available_scopes()


@router.get("/agent-tokens", response_model=list[AgentTokenResponse])
@limit("default")
async def list_agent_tokens(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> list[AgentTokenResponse]:
    _ = request
    tokens = await service.list_agent_tokens(db, UUID(payload.sub))
    return [
        AgentTokenResponse(
            id=t.id,
            name=t.name,
            token_prefix=t.token_prefix,
            scopes=t.scopes,
            max_spend_per_order_minor=t.max_spend_per_order_minor,
            max_lifetime_spend_minor=t.max_lifetime_spend_minor,
            spent_so_far_minor=t.spent_so_far_minor,
            expires_at=t.expires_at,
            revoked_at=t.revoked_at,
            last_used_at=t.last_used_at,
            created_at=t.created_at,
        )
        for t in tokens
    ]


@router.patch("/agent-tokens/{token_id}", response_model=AgentTokenResponse)
@limit("default")
async def update_agent_token(
    request: Request,
    token_id: UUID,
    body: AgentTokenUpdate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> AgentTokenResponse:
    """Selectively update an agent token's name, scopes, or spending limits without rotating the token secret."""
    _ = request
    try:
        token = await service.update_agent_token(db, UUID(payload.sub), token_id, body)
    except AgentTokenNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "agent_token_not_found", str(exc)) from exc
    except ValueError as exc:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_spend_caps", str(exc)
        ) from exc
    return AgentTokenResponse(
        id=token.id,
        name=token.name,
        token_prefix=token.token_prefix,
        scopes=token.scopes,
        max_spend_per_order_minor=token.max_spend_per_order_minor,
        max_lifetime_spend_minor=token.max_lifetime_spend_minor,
        spent_so_far_minor=token.spent_so_far_minor,
        expires_at=token.expires_at,
        revoked_at=token.revoked_at,
        last_used_at=token.last_used_at,
        created_at=token.created_at,
    )


@router.delete("/agent-tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
@limit("default")
async def revoke_agent_token(
    request: Request,
    token_id: UUID,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.revoke_agent_token(db, UUID(payload.sub), token_id)
    except AgentTokenNotFoundError as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, "agent_token_not_found", str(exc)) from exc
