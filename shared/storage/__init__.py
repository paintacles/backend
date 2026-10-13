"""Object storage boundary (R2/S3-compatible). Artwork assets are immutable
referenced revisions; fulfillment uses the snapshot frozen at order time."""

from typing import Protocol


class ObjectStore(Protocol):
    async def put(self, *, key: str, data: bytes, content_type: str) -> str:
        """Store bytes, return the immutable asset key/URL."""
        ...

    async def get(self, *, key: str) -> bytes:
        ...
