"""Non-repudiation audit logging for Paintacles MCP tool executions."""

import time
from collections.abc import Callable
from functools import wraps
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from domains.customers import repository as customer_repo
from domains.customers.models import AgentAuditLog
from domains.mcp.deps import AgentContext

log = get_logger("paintacles.mcp.audit")

_REDACTED_KEYS = frozenset({"card", "cvv", "pan", "expiry", "password", "token", "secret"})


def _sanitize_arguments(args: Any) -> Any:
    """Recursively scrub secrets from arguments before writing to audit logs."""
    if isinstance(args, dict):
        return {
            k: "[REDACTED]"
            if any(r in k.lower() for r in _REDACTED_KEYS)
            else _sanitize_arguments(v)
            for k, v in args.items()
        }
    elif isinstance(args, list):
        return [_sanitize_arguments(v) for v in args]
    return args


async def record_tool_audit(
    db: AsyncSession,
    context: AgentContext,
    tool_name: str,
    arguments: dict,
    status: str,
    latency_ms: int,
) -> None:
    """Persist an immutable audit record for an executed agent tool."""
    try:
        audit_entry = AgentAuditLog(
            token_id=context.token_id,
            customer_id=context.customer_id,
            tool_name=tool_name,
            arguments=_sanitize_arguments(arguments),
            status=status,
            latency_ms=latency_ms,
        )
        await customer_repo.save(db, audit_entry)
    except SQLAlchemyError as exc:
        log.warning("Failed to write agent audit log entry: %s", exc)


def audit_tool(tool_name: str) -> Callable:
    """Decorator to measure and log tool invocation latency and status."""

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            db = kwargs.get("db")
            context = kwargs.get("context")
            tool_args = kwargs.get("arguments", {})

            start = time.monotonic()
            outcome = "success"
            try:
                result = await func(*args, **kwargs)
                return result
            except Exception:
                outcome = "error"
                raise
            finally:
                duration_ms = int((time.monotonic() - start) * 1000)
                if db is not None and isinstance(context, AgentContext):
                    await record_tool_audit(
                        db=db,
                        context=context,
                        tool_name=tool_name,
                        arguments=tool_args,
                        status=outcome,
                        latency_ms=duration_ms,
                    )

        return wrapper

    return decorator
