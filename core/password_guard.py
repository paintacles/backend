"""Wrong-password defence shared by customers and admins.

Five wrong answers inside 15 minutes lock the account for 15 minutes; while it is locked even
the right password is refused. The counters live on the principal (`failed_login_count`,
`failed_login_at`, `locked_until`) and are COMMITTED before the failure is raised, since the
caller's transaction rolls back on the error.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from core.security import averify_password

MAX_FAILED_ATTEMPTS = 5
FAILURE_WINDOW = timedelta(minutes=15)
LOCK_FOR = timedelta(minutes=15)


class Lockable(Protocol):
    """Protocol for principals that can be locked out following failed login attempts.

    Attributes use ``Any`` so SQLAlchemy's mapped column descriptors (``Mapped[str]``,
    ``Mapped[int]``, ``Mapped[datetime | None]``) on model instances satisfy the protocol
    under static type checkers without descriptor variance errors.
    """

    password_hash: Any
    failed_login_count: Any
    failed_login_at: Any
    locked_until: Any


def _aware(moment: datetime) -> datetime:
    """Ensure a datetime object has UTC timezone information.

    :param moment: Datetime timestamp to make timezone-aware.
    :return: Timezone-aware datetime instance in UTC.
    """
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def assert_not_locked(
    principal: Lockable, locked: Callable[[int], Exception], now: datetime | None = None
) -> None:
    """Ensure the principal is not locked out; raise `locked(seconds_left)` if it is.

    :param principal: Account or credential principal to check lockout status for.
    :param locked: Factory producing the exception to raise if locked, receiving seconds remaining.
    :param now: Optional override for the current UTC timestamp (useful in tests).
    """
    now = now or datetime.now(UTC)
    if principal.locked_until is not None and _aware(principal.locked_until) > now:
        left = int((_aware(principal.locked_until) - now).total_seconds())
        raise locked(max(left, 1))


def clear(principal: Lockable) -> bool:
    """Forget past failures. True when anything changed (the caller then saves).

    :param principal: Account or credential principal to reset failure counters for.
    :return: True if any counter or lock timestamp was cleared, False otherwise.
    """
    changed = bool(
        principal.failed_login_count or principal.failed_login_at or principal.locked_until
    )
    principal.failed_login_count = 0
    principal.failed_login_at = None
    principal.locked_until = None
    return changed


async def fail(
    db: AsyncSession,
    principal: Lockable,
    wrong: Callable[[], Exception],
    on_lock: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Count one failure (locking at the fifth), commit the count, raise `wrong()`.

    :param db: Active asynchronous database session.
    :param principal: Account or credential principal whose failure counters to advance.
    :param wrong: Factory producing the exception to raise after recording the failure.
    :param on_lock: Optional async callback invoked when lockout threshold is triggered.
    """
    now = datetime.now(UTC)
    recent = (
        principal.failed_login_at is not None
        and now - _aware(principal.failed_login_at) < FAILURE_WINDOW
    )
    count = (principal.failed_login_count if recent else 0) + 1
    principal.failed_login_at = now
    if count >= MAX_FAILED_ATTEMPTS:
        principal.locked_until = now + LOCK_FOR
        count = 0
        if on_lock is not None:
            await on_lock()
    principal.failed_login_count = count
    db.add(principal)
    await db.flush()
    await db.refresh(principal)
    await db.commit()
    raise wrong()


async def check_password(
    db: AsyncSession,
    principal: Lockable,
    password: str,
    *,
    wrong: Callable[[], Exception],
    locked: Callable[[int], Exception],
    on_lock: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Verify password against stored hash, enforcing lockout limits on consecutive failures.

    :param db: Active asynchronous database session.
    :param principal: Account or credential principal to authenticate.
    :param password: Candidate plaintext password to verify.
    :param wrong: Factory producing the exception to raise on authentication failure.
    :param locked: Factory producing the exception to raise if the account is currently locked.
    :param on_lock: Optional async callback invoked when lockout threshold is triggered.
    """
    assert_not_locked(principal, locked)
    if await averify_password(principal.password_hash, password):
        if clear(principal):
            db.add(principal)
            await db.flush()
            await db.refresh(principal)
        return
    await fail(db, principal, wrong, on_lock)
