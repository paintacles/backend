"""Authentication, scope resolution, and dependency injection for Paintacles MCP."""

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Depends, Header, Request, status
from sqlalchemy import or_, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.db import get_db
from core.errors import AppError
from core.security import AgentScope, expand_scopes
from domains.customers import repository as customer_repo
from domains.customers.models import AgentToken
from domains.mcp.errors import InsufficientScopeError


@dataclass
class AgentContext:
    customer_id: UUID | None = None
    token_id: UUID | None = None
    token_prefix: str | None = None
    scopes: set[str] = field(default_factory=set)
    max_spend_per_order_minor: int | None = None
    max_lifetime_spend_minor: int | None = None
    spent_so_far_minor: int = 0
    is_authenticated: bool = False

    def has_scope(self, scope: str | AgentScope) -> bool:
        target = scope.value if isinstance(scope, AgentScope) else str(scope)
        return target in self.scopes

    def assert_scope(self, scope: str | AgentScope) -> None:
        target = scope.value if isinstance(scope, AgentScope) else str(scope)
        if not self.has_scope(target):
            raise InsufficientScopeError(target)


# Public default scopes accessible without authentication
PUBLIC_SCOPES = {
    AgentScope.CATALOG_READ.value,
    AgentScope.REVIEWS_READ.value,
}


async def get_agent_context(
    request: Request,
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> AgentContext:
    """Resolve the caller's agent credentials from Authorization header.

    If no credentials are provided, returns an anonymous context with public scopes only.
    If credentials are provided, validates SHA-256 hash, active status, and expiration.
    """
    _ = request
    if not authorization or not authorization.strip():
        return AgentContext(scopes=PUBLIC_SCOPES, is_authenticated=False)

    parts = authorization.strip().split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AppError(
            status.HTTP_401_UNAUTHORIZED,
            "invalid_auth_header",
            "Authorization header must be Bearer token",
        )

    raw_token = parts[1]
    if not raw_token.startswith("pnt_agent_"):
        raise AppError(
            status.HTTP_401_UNAUTHORIZED,
            "invalid_agent_token",
            "Agent token must carry pnt_agent_ prefix",
        )

    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    agent_token = await customer_repo.get_agent_token_by_hash(db, token_hash)
    if agent_token is None:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "invalid_agent_token", "Agent token not recognized"
        )

    customer = await customer_repo.get_customer(db, agent_token.customer_id)
    if customer is None or customer.deleted_at is not None:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "account_deleted", "Customer account no longer exists"
        )

    now = datetime.now(UTC)
    if customer.locked_until is not None:
        locked_until = (
            customer.locked_until.replace(tzinfo=UTC)
            if customer.locked_until.tzinfo is None
            else customer.locked_until
        )
        if locked_until > now:
            raise AppError(
                status.HTTP_403_FORBIDDEN,
                "account_locked",
                "Customer account is temporarily locked",
            )

    if agent_token.revoked_at is not None:
        raise AppError(
            status.HTTP_401_UNAUTHORIZED, "token_revoked", "Agent token has been revoked"
        )

    expires_at = (
        agent_token.expires_at.replace(tzinfo=UTC)
        if agent_token.expires_at is not None and agent_token.expires_at.tzinfo is None
        else agent_token.expires_at
    )
    if expires_at is not None and expires_at <= now:
        raise AppError(status.HTTP_401_UNAUTHORIZED, "token_expired", "Agent token has expired")

    last_used = (
        agent_token.last_used_at.replace(tzinfo=UTC)
        if agent_token.last_used_at is not None and agent_token.last_used_at.tzinfo is None
        else agent_token.last_used_at
    )
    # Update last_used_at throttled to at most once per 60 seconds atomically to avoid row-lock contention
    if last_used is None or (now - last_used).total_seconds() > 60:
        await db.execute(
            update(AgentToken)
            .where(
                AgentToken.id == agent_token.id,
                or_(
                    AgentToken.last_used_at.is_(None),
                    AgentToken.last_used_at < now - timedelta(seconds=60),
                ),
            )
            .values(last_used_at=now)
        )

    effective_scopes = expand_scopes(agent_token.scopes or [])

    return AgentContext(
        customer_id=agent_token.customer_id,
        token_id=agent_token.id,
        token_prefix=agent_token.token_prefix,
        scopes=effective_scopes,
        max_spend_per_order_minor=agent_token.max_spend_per_order_minor,
        max_lifetime_spend_minor=agent_token.max_lifetime_spend_minor,
        spent_so_far_minor=agent_token.spent_so_far_minor,
        is_authenticated=True,
    )
