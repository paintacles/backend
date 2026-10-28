"""The admin team: invitations, roles, disabling, authenticator resets, audit log.
Reading the team is open to every admin; every change and the audit log are owners only."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.pagination import PaginatedResponse, PaginationParams, pagination
from core.rate_limit import limit
from domains.admin import auth_repository as repo
from domains.admin import team_service as service
from domains.admin.auth_schemas import (
    AdminProfile,
    AuditEntry,
    InviteRequest,
    InviteResponse,
    RoleChange,
)
from domains.admin.deps import current_admin, require_owner
from domains.admin.errors import (
    AdminExistsError,
    AdminNotFoundError,
    InvalidAdminTokenError,
    TeamRuleError,
    UnconfirmedError,
)
from domains.admin.models import Admin
from domains.admin.schemas import ReasonedRequest

router = APIRouter(prefix="/admin/team", tags=["admin-team"])


class TeamResponse(BaseModel):
    admins: list[AdminProfile]
    invites: list[InviteResponse]


def _errors(exc: Exception) -> AppError:
    """Map domain exceptions to corresponding AppError HTTP responses.

    :param exc: Caught domain exception.
    :return: Formatted AppError instance.
    """
    if isinstance(exc, UnconfirmedError):
        return AppError(status.HTTP_422_UNPROCESSABLE_CONTENT, "unconfirmed", str(exc))
    if isinstance(exc, AdminNotFoundError):
        return AppError(status.HTTP_404_NOT_FOUND, "admin_not_found", str(exc))
    if isinstance(exc, AdminExistsError):
        return AppError(status.HTTP_409_CONFLICT, "admin_exists", str(exc), field="email")
    if isinstance(exc, TeamRuleError):
        return AppError(status.HTTP_409_CONFLICT, exc.code, str(exc))
    if isinstance(exc, InvalidAdminTokenError):
        return AppError(status.HTTP_404_NOT_FOUND, "invite_not_found", "No such pending invitation")
    raise exc


@router.get("", response_model=TeamResponse)
@limit("default")
async def team(
    request: Request, _admin: Admin = Depends(current_admin), db: AsyncSession = Depends(get_db)
) -> TeamResponse:
    _ = request
    admins, invites = await service.list_team(db)
    return TeamResponse(
        admins=[AdminProfile.model_validate(a) for a in admins],
        invites=[InviteResponse.model_validate(i) for i in invites],
    )


@router.post("/invites", response_model=InviteResponse, status_code=201)
@limit("auth")
async def invite(
    request: Request,
    body: InviteRequest,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> InviteResponse:
    """Invite someone by email. The link (valid 72 hours, once) is emailed to them; a new
    invitation to the same address replaces the old."""
    _ = request
    try:
        row = await service.invite(db, owner, body.email, body.role, body.reason, body.confirmed)
    except (UnconfirmedError, AdminExistsError) as exc:
        raise _errors(exc) from None
    return InviteResponse.model_validate(row)


@router.post("/invites/{invite_id}/revoke", status_code=204)
@limit("default")
async def revoke_invite(
    request: Request,
    invite_id: UUID,
    body: ReasonedRequest,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    try:
        await service.revoke_invite(db, owner, invite_id, body.reason, body.confirmed)
    except (UnconfirmedError, InvalidAdminTokenError) as exc:
        raise _errors(exc) from None


async def _run(call, db_error=(UnconfirmedError, AdminNotFoundError, TeamRuleError)):
    """Execute an awaitable administrative call and translate caught domain errors into AppErrors.

    :param call: Awaitable coroutine to run.
    :param db_error: Tuple of exception classes to intercept.
    :return: Result of the awaited coroutine.
    """
    try:
        return await call
    except db_error as exc:
        raise _errors(exc) from None


@router.post("/admins/{admin_id}/role", response_model=AdminProfile)
@limit("default")
async def change_role(
    request: Request,
    admin_id: UUID,
    body: RoleChange,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> AdminProfile:
    _ = request
    target = await _run(
        service.change_role(db, owner, admin_id, body.role, body.reason, body.confirmed)
    )
    return AdminProfile.model_validate(target)


@router.post("/admins/{admin_id}/disable", response_model=AdminProfile)
@limit("default")
async def disable(
    request: Request,
    admin_id: UUID,
    body: ReasonedRequest,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> AdminProfile:
    """Stops sign-in and ends their sessions immediately."""
    _ = request
    target = await _run(service.disable(db, owner, admin_id, body.reason, body.confirmed))
    return AdminProfile.model_validate(target)


@router.post("/admins/{admin_id}/enable", response_model=AdminProfile)
@limit("default")
async def enable(
    request: Request,
    admin_id: UUID,
    body: ReasonedRequest,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> AdminProfile:
    _ = request
    target = await _run(service.enable(db, owner, admin_id, body.reason, body.confirmed))
    return AdminProfile.model_validate(target)


@router.post("/admins/{admin_id}/reset-mfa", response_model=AdminProfile)
@limit("default")
async def reset_mfa(
    request: Request,
    admin_id: UUID,
    body: ReasonedRequest,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> AdminProfile:
    """Invalidate their authenticator and sign them out; they get an email link to set up a new one."""
    _ = request
    target = await _run(service.reset_mfa(db, owner, admin_id, body.reason, body.confirmed))
    return AdminProfile.model_validate(target)


@router.post("/admins/{admin_id}/sign-out", status_code=204)
@limit("default")
async def sign_out(
    request: Request,
    admin_id: UUID,
    body: ReasonedRequest,
    owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> None:
    _ = request
    await _run(service.sign_out(db, owner, admin_id, body.reason, body.confirmed))


@router.get("/audit-log", response_model=PaginatedResponse[AuditEntry])
@limit("default")
async def audit_log(
    request: Request,
    action: str | None = None,
    admin_id: UUID | None = None,
    params: PaginationParams = Depends(pagination),
    _owner: Admin = Depends(require_owner),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[AuditEntry]:
    _ = request
    rows, total = await repo.list_audit(
        db, params.page_size, (params.page - 1) * params.page_size, action=action, admin_id=admin_id
    )
    return PaginatedResponse.build([AuditEntry.model_validate(r) for r in rows], total, params)
