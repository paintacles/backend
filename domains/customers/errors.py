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
