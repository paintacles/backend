"""Who is the admin making this request, and are they an owner."""

from uuid import UUID

from fastapi import Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.dependencies import require_admin
from core.errors import AppError
from core.security import TokenPayload
from domains.admin import auth_repository as repo
from domains.admin.models import ACTIVE, OWNER, Admin


async def current_admin(
    payload: TokenPayload = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> Admin:
    admin = await repo.get_admin(db, UUID(payload.sub))
    if admin is None or admin.status != ACTIVE:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "session_ended", "Session ended, sign in again"
        )
    return admin


async def require_owner(admin: Admin = Depends(current_admin)) -> Admin:
    """FastAPI route dependency ensuring the authenticated admin has the owner role.

    :param admin: Authenticated current admin model instance.
    :return: Admin model instance with owner role confirmed.
    """
    if admin.role != OWNER:
        raise AppError(status.HTTP_403_FORBIDDEN, "owner_required", "Only an owner can do this")
    return admin
