"""In-memory R2 for tests.

Patches the *blocking* primitives in shared.storage.r2 (head/range-read/hash/copy/
delete/put/presign), so everything above them, including `inspect_object` and the
async wrappers, runs unmodified against a bucket that has real ETag semantics:
a read or copy pinned to a stale ETag fails the way S3 does.
"""

import hashlib
from collections.abc import Callable

from shared.storage import r2
from shared.storage.errors import StorageError


class FakeBucket:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str, str]] = {}  # key -> (data, type, etag)
        self._writes = 0
        self.after_head: Callable[[str], None] | None = None  # test hooks: swap/fail mid-flow
        self.after_hash: Callable[[str], None] | None = None
        self.head_error: Exception | None = None

    # -- test-side helpers -------------------------------------------------------------

    def put(self, key: str, data: bytes, content_type: str = "") -> None:
        self._writes += 1
        etag = f'"{hashlib.md5(data).hexdigest()}-{self._writes}"'  # changes on every write
        self.objects[key] = (data, content_type, etag)

    def keys(self, prefix: str = "") -> list[str]:
        return sorted(k for k in self.objects if k.startswith(prefix))

    # -- the r2 primitives -------------------------------------------------------------

    def head_object(self, key: str):
        if self.head_error is not None:
            raise self.head_error
        item = self.objects.get(key)
        if item is None:
            return None
        result = (len(item[0]), item[2])
        if self.after_head:
            self.after_head(key)
        return result

    def _pinned(self, key: str, etag: str) -> bytes:
        item = self.objects.get(key)
        if item is None or item[2] != etag:
            raise StorageError("the uploaded file changed while it was being checked")
        return item[0]

    def read_range(self, key: str, start: int, length: int, etag: str) -> bytes:
        return self._pinned(key, etag)[start : start + length]

    def hash_object(self, key: str, etag: str):
        data = self._pinned(key, etag)
        result = (hashlib.sha256(data).hexdigest(), len(data))
        if self.after_hash:
            self.after_hash(key)
        return result

    def copy_object(self, src: str, dst: str, content_type: str, etag: str) -> None:
        data = self._pinned(src, etag)
        self.put(dst, data, content_type)

    def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)

    def put_bytes(
        self, key: str, data: bytes, content_type: str, cache_control: str | None = None
    ) -> None:
        self.put(key, data, content_type)

    def install(self, monkeypatch) -> FakeBucket:
        for name in (
            "head_object",
            "read_range",
            "hash_object",
            "copy_object",
            "delete_object",
            "put_bytes",
        ):
            monkeypatch.setattr(r2, name, getattr(self, name))
        monkeypatch.setattr(
            r2,
            "presigned_upload_url",
            lambda key, content_type, expires_in=3600: (
                f"https://r2.example/{key}?type={content_type}&ttl={expires_in}"
            ),
        )
        monkeypatch.setattr(
            r2,
            "presigned_download_url",
            lambda key, expires_in=3600: f"https://signed.example/{key}?ttl={expires_in}",
        )
        return self
