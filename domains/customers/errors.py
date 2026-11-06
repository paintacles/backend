"""Customer domain errors. Raised by services, mapped to HTTP by routers."""

from uuid import UUID


class EmailTakenError(Exception):
    def __init__(self, email: str) -> None:
        super().__init__("email already registered")
        self.email = email


class InvalidCredentialsError(Exception):
    def __init__(self) -> None:
        super().__init__("invalid email or password")


class AddressNotFoundError(Exception):
    def __init__(self, address_id: UUID) -> None:
        super().__init__(f"address not found: {address_id}")
        self.address_id = address_id


class AddressInvalidError(Exception):
    """The address, once merged with an edit, breaks a country rule. `code` is one of the
    stable codes in shared/validation.py and `field` the input that failed."""

    def __init__(self, field: str, code: str) -> None:
        super().__init__(code)
        self.field = field
        self.code = code


class InvalidRefreshTokenError(Exception):
    """Unknown, spent, expired or revoked refresh token."""


class InvalidEmailedTokenError(Exception):
    """An emailed token that is unknown, used, expired, or for an address since changed."""


class ResendTooSoonError(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("a message was sent a moment ago")
        self.retry_after_seconds = retry_after_seconds


class EmailNotVerifiedError(Exception):
    def __init__(self) -> None:
        super().__init__("confirm your email address before ordering")


class AccountLockedError(Exception):
    """Too many wrong passwords in a short time; try again after the lock lapses."""

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("too many failed attempts, try again later")
        self.retry_after_seconds = retry_after_seconds


class EmailUnchangedError(Exception):
    def __init__(self) -> None:
        super().__init__("that is already your email address")


class BirthdayLockedError(Exception):
    """The birthday month was set less than a year ago and cannot be changed yet."""

    def __init__(self, can_change_after: object) -> None:
        super().__init__("the birthday month can be changed once a year")
        self.can_change_after = can_change_after


class AgentTokenNotFoundError(Exception):
    def __init__(self, token_id: UUID) -> None:
        super().__init__(f"agent token not found: {token_id}")
        self.token_id = token_id
