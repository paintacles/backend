"""Storage exceptions, shared by the R2 client and the file inspectors."""


class StorageError(Exception):
    """The upload itself is unacceptable (type, size, content). A client error."""


class StorageUnavailableError(StorageError):
    """The storage backend is misconfigured or failing. A server-side condition:
    the message is fixed and generic, details go to the log only."""

    def __init__(self) -> None:
        super().__init__("storage backend unavailable")
