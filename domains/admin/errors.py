"""Admin domain errors."""

from uuid import UUID


class OverrideNotAllowedError(Exception):
    def __init__(self, order_id: UUID, status: str) -> None:
        super().__init__(f"override allowed only before charge, order is {status}: {order_id}")
        self.order_id = order_id
        self.status = status


class UnconfirmedError(Exception):
    def __init__(self) -> None:
        super().__init__("confirmed must be true — unsafe actions need explicit second intent")


class RateChangeTooLargeError(Exception):
    def __init__(self, currency: str, change_percent: float) -> None:
        super().__init__(
            f"{currency} rate would move {change_percent:.1f}%; send allow_large_change to confirm it"
        )
        self.currency = currency


class UnsupportedRateCurrencyError(Exception):
    def __init__(self, currency: str) -> None:
        super().__init__(f"{currency} is USD or not a supported currency")
        self.currency = currency


class AdminInvalidCredentialsError(Exception):
    """Wrong email, password, authenticator code or a disabled account: never says which."""


class AdminMfaRequiredError(Exception):
    """The password was right and the authenticator is on, but no code was sent: ask for it."""


class AdminLockedError(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("too many failed attempts, try again later")
        self.retry_after_seconds = retry_after_seconds


class InvalidAdminTokenError(Exception):
    """An emailed link that is unknown, used or expired."""


class InvalidAdminRefreshError(Exception):
    """Unknown, spent, expired or revoked refresh token."""


class AdminExistsError(Exception):
    def __init__(self, email: str) -> None:
        super().__init__(f"{email} already has an admin account")


class AdminNotFoundError(Exception):
    def __init__(self, admin_id: object) -> None:
        super().__init__(f"admin not found: {admin_id}")


class TeamRuleError(Exception):
    """A team change that would leave the console without an owner, or lock out the actor."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ResendTooSoonError(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("a message was sent a moment ago")
        self.retry_after_seconds = retry_after_seconds


class AdminMfaAlreadyEnabledError(Exception):
    """The authenticator is already on: switch it off before setting up another."""


class AdminMfaNotEnabledError(Exception):
    """The authenticator is off, so there is nothing to switch off or to back up."""


class AdminMfaNotStartedError(Exception):
    """No authenticator setup is in progress to confirm."""
