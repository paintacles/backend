"""Privacy routes: download everything we hold, or delete the account. Both re-ask for the
password, so a borrowed or stolen session cannot take the data or close the account."""

import json
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_customer
from core.errors import AppError
from core.rate_limit import limit
from core.security import TokenPayload
from domains.account import service
from domains.account.errors import OpenOrdersError
from domains.customers.errors import AccountLockedError, InvalidCredentialsError

router = APIRouter(prefix="/customers/me", tags=["account"])


class PasswordConfirm(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


class DeleteAccount(PasswordConfirm):
    confirm: bool

    @field_validator("confirm")
    @classmethod
    def _must_confirm(cls, value: bool) -> bool:
        """Validate that account deletion confirmation flag is true.

        :param value: Boolean confirmation value.
        :return: Confirmed boolean value.
        """
        if not value:
            raise ValueError("confirm must be true to delete the account")
        return value


def _password_errors(exc: Exception) -> AppError:
    """Map password authentication exceptions to standard AppError responses.

    :param exc: Raised exception during password verification.
    :return: AppError with status 429 for lockouts or 401 for bad credentials.
    """
    if isinstance(exc, AccountLockedError):
        return AppError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_attempts",
            str(exc),
            meta={"retry_after_seconds": exc.retry_after_seconds},
        )
    return AppError(status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Password is wrong")


@router.post("/export")
@limit("auth")
async def export_data(
    request: Request,
    body: PasswordConfirm,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Everything we hold about the account, as one JSON file."""
    _ = request
    try:
        document = await service.export_data(db, UUID(payload.sub), body.password)
    except (InvalidCredentialsError, AccountLockedError) as exc:
        raise _password_errors(exc) from None
    return Response(
        content=json.dumps(document, indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="paintacles-account-data.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/deletion", status_code=204)
@limit("auth")
async def delete_account(
    request: Request,
    body: DeleteAccount,
    payload: TokenPayload = Depends(require_customer),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete the account and its personal data. Cannot be undone."""
    _ = request
    try:
        await service.delete_account(db, UUID(payload.sub), body.password)
    except (InvalidCredentialsError, AccountLockedError) as exc:
        raise _password_errors(exc) from None
    except OpenOrdersError as exc:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "account_has_open_orders",
            str(exc),
            meta={"order_numbers": exc.order_numbers},
        ) from None
