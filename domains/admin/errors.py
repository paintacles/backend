"""Admin domain errors."""

from uuid import UUID

# The "status" an override is refused with when the order was built in the admin builder, whose
# prices are checked against a floor that an override would bypass.
ADMIN_CREATED = "admin_created"


class OverrideNotAllowedError(Exception):
    def __init__(self, order_id: UUID, status: str) -> None:
        """Initialize with order ID and current status.

        :param order_id: Order UUID.
        :param status: Current order status string.
        """
        if status == ADMIN_CREATED:
            super().__init__(
                f"the total of an admin-created order cannot be overridden: {order_id}. "
                "Cancel it and create a new one so the price floor always holds"
            )
        else:
            super().__init__(f"override allowed only before charge, order is {status}: {order_id}")
        self.order_id = order_id
        self.status = status


class UnconfirmedError(Exception):
    def __init__(self) -> None:
        """Initialize unconfirmed action error."""
        super().__init__("confirmed must be true — unsafe actions need explicit second intent")


class RateChangeTooLargeError(Exception):
    def __init__(self, currency: str, change_percent: float) -> None:
        """Initialize with target currency and attempted change percentage.

        :param currency: Three-letter currency code.
        :param change_percent: Attempted rate change percentage.
        """
        super().__init__(
            f"{currency} rate would move {change_percent:.1f}%; send allow_large_change to confirm it"
        )
        self.currency = currency


class UnsupportedRateCurrencyError(Exception):
    def __init__(self, currency: str) -> None:
        """Initialize with unsupported currency code.

        :param currency: Currency code string.
        """
        super().__init__(f"{currency} is USD or not a supported currency")
        self.currency = currency


class AdminInvalidCredentialsError(Exception):
    """Wrong email, password, authenticator code or a disabled account: never says which."""


class AdminMfaRequiredError(Exception):
    """The password was right and the authenticator is on, but no code was sent: ask for it."""


class AdminLockedError(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        """Initialize with lockout retry cooldown in seconds.

        :param retry_after_seconds: Seconds before next attempt is allowed.
        """
        super().__init__("too many failed attempts, try again later")
        self.retry_after_seconds = retry_after_seconds


class InvalidAdminTokenError(Exception):
    """An emailed link that is unknown, used or expired."""


class InvalidAdminRefreshError(Exception):
    """Unknown, spent, expired or revoked refresh token."""


class AdminExistsError(Exception):
    def __init__(self, email: str) -> None:
        """Initialize with conflicting admin email address.

        :param email: Existing admin email string.
        """
        super().__init__(f"{email} already has an admin account")


class AdminNotFoundError(Exception):
    def __init__(self, admin_id: object) -> None:
        """Initialize with missing admin identifier.

        :param admin_id: Admin identifier.
        """
        super().__init__(f"admin not found: {admin_id}")


class TeamRuleError(Exception):
    """A team change that would leave the console without an owner, or lock out the actor."""

    def __init__(self, code: str, message: str) -> None:
        """Initialize with machine code and descriptive error message.

        :param code: Machine-readable rule violation code.
        :param message: Human-readable explanation.
        """
        super().__init__(message)
        self.code = code


class ResendTooSoonError(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        """Initialize with remaining cooldown seconds.

        :param retry_after_seconds: Seconds until resend is permitted.
        """
        super().__init__("a message was sent a moment ago")
        self.retry_after_seconds = retry_after_seconds


class AdminMfaAlreadyEnabledError(Exception):
    """The authenticator is already on: switch it off before setting up another."""


class AdminMfaNotEnabledError(Exception):
    """The authenticator is off, so there is nothing to switch off or to back up."""


class AdminMfaNotStartedError(Exception):
    """No authenticator setup is in progress to confirm."""
