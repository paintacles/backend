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
from core.pagination import PaginatedResponse, PaginationParams
from core.rate_limit import limit
from core.security import TokenPayload
from domains.customers import service
from domains.customers.errors import (
    AddressNotFoundError,
    EmailTakenError,
    InvalidCredentialsError,
)
from domains.customers.schemas import (
    AddressCreate,
    AddressResponse,
    AddressUpdate,
    AuthResponse,
    CustomerResponse,
    CustomerUpdate,
    LoginRequest,
    PasswordChange,
    RegisterRequest,
)

router = APIRouter(prefix="/customers", tags=["customers"])


@router.post("/register", response_model=AuthResponse, status_code=201)
@limit("auth")
async def register(
    request: Request,
    body: RegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    _ = request
    try:
        customer, token = await service.register(db, body)
    except EmailTakenError:
        raise AppError(
            status.HTTP_409_CONFLICT, "email_taken", "Email already registered"
        ) from None
    return AuthResponse(customer=customer, token=token)


@router.post("/login", response_model=AuthResponse)
@limit("auth")
async def login(
    request: Request,
    body: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    _ = request
    try:
        customer, token = await service.login(db, body.email, body.password)
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Invalid email or password"
        ) from None
    return AuthResponse(customer=customer, token=token)


@router.get("/me", response_model=CustomerResponse)
@limit("default")
async def get_me(
    request: Request,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CustomerResponse:
    _ = request
    try:
        return await service.get_profile(db, UUID(payload.sub))
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_gone", "Account no longer exists"
        ) from None


@router.patch("/me", response_model=CustomerResponse)
@limit("default")
async def update_me(
    request: Request,
    body: CustomerUpdate,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> CustomerResponse:
    _ = request
    try:
        return await service.update_profile(db, UUID(payload.sub), body)
    except EmailTakenError:
        raise AppError(
            status.HTTP_409_CONFLICT, "email_taken", "Email already registered"
        ) from None
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_gone", "Account no longer exists"
        ) from None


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
        await service.change_password(db, UUID(payload.sub), body)
    except InvalidCredentialsError:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Current password is wrong"
        ) from None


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
    page: int = 1,
    page_size: int = 20,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AddressResponse]:
    _ = request
    params = PaginationParams(page=page, page_size=page_size)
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
