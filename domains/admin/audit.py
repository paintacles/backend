"""The admin audit trail: one append-only row per administrative action."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from domains.admin import auth_repository as repo
from domains.admin.models import Admin


async def record(
    db: AsyncSession,
    admin: Admin | tuple[UUID | None, str],
    action: str,
    target_type: str | None = None,
    target_id: object = None,
    **meta: object,
) -> None:
    """`admin` is the acting Admin, or (id, email) when only those are at hand (a sign-in that
    failed, a script). Values in `meta` must be plain JSON; never put secrets in it."""
    admin_id, email = (admin.id, admin.email) if isinstance(admin, Admin) else admin
    await repo.add_audit(
        db,
        admin_id=admin_id,
        admin_email=email,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        meta={k: v for k, v in meta.items() if v is not None},
        now=datetime.now(UTC),
    )
