"""R2 object store (S3-compatible boto3 client).

Artwork keys are content-addressed: artworks/{sha256}.{ext}. Same bytes →
same key (deduplication); new bytes → new key (immutability). Uploads run
in threads (boto3 is blocking) via the async wrappers.
"""

import asyncio
import hashlib
import logging
import mimetypes
import os
from collections.abc import Callable
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from shared.storage.errors import StorageError, StorageUnavailableError

ALLOWED_CONTENT_TYPES = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/tiff": "tiff",
    "application/pdf": "pdf",
}
MAX_BYTES = 100 * 1024 * 1024  # 100 MiB per file

log = logging.getLogger("paintacles.storage")

# Leading-bytes check per declared type. The content type is client-supplied, so
# on its own it proves nothing about the bytes we are about to store and print.
_SIGNATURES: dict[str, Callable[[bytes], bool]] = {
    "image/png": lambda d: d.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": lambda d: d.startswith(b"\xff\xd8\xff"),
    "image/webp": lambda d: d[:4] == b"RIFF" and d[8:12] == b"WEBP",
    "image/tiff": lambda d: d[:4] in (b"II*\x00", b"MM\x00*"),
    "application/pdf": lambda d: b"%PDF-" in d[:1024],
}


def _config() -> tuple[str, str, str, str]:
    endpoint = os.getenv("R2_ENDPOINT", "")
    bucket = os.getenv("R2_BUCKET", "")
    key = os.getenv("R2_ACCESS_KEY", "")
    secret = os.getenv("R2_SECRET_KEY", "")
    if not (endpoint and bucket and key and secret):
        log.error("R2_ENDPOINT/R2_BUCKET/R2_ACCESS_KEY/R2_SECRET_KEY must all be set")
        raise StorageUnavailableError()
    return endpoint, bucket, key, secret


def _client() -> Any:
    endpoint, _bucket, key, secret = _config()
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=key,
        aws_secret_access_key=secret,
        region_name="auto",
    )


SIGNATURE_PREFIX_BYTES = 1024  # enough for every signature above (PDF allows 1 KiB of lead-in)


def matches_signature(prefix: bytes, content_type: str) -> bool:
    """Do the leading bytes look like the declared type? Needs SIGNATURE_PREFIX_BYTES."""
    check = _SIGNATURES.get(content_type)
    return bool(check and check(prefix))


def validate_upload(data: bytes, content_type: str) -> str:
    """Returns the file extension. Rejects unknown types and oversize files."""
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise StorageError(f"content type not allowed: {content_type}")
    if len(data) > MAX_BYTES:
        raise StorageError(f"file too large: {len(data)} > {MAX_BYTES}")
    if not data:
        raise StorageError("empty file")
    if not matches_signature(data, content_type):
        raise StorageError(f"file content does not match declared type: {content_type}")
    return ALLOWED_CONTENT_TYPES[content_type]


def storage_key_for_digest(digest: str, extension: str) -> str:
    return f"artworks/{digest}.{extension}"


def storage_key(data: bytes, extension: str) -> str:
    return storage_key_for_digest(hashlib.sha256(data).hexdigest(), extension)


def put_bytes(key: str, data: bytes, content_type: str, cache_control: str | None = None) -> None:
    _, bucket, _, _ = _config()
    extra = {"CacheControl": cache_control} if cache_control else {}
    try:
        _client().put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type, **extra)
    except (BotoCoreError, ClientError) as exc:
        log.error("r2 put_object failed: %s", exc)
        raise StorageUnavailableError() from exc


def get_bytes(key: str) -> bytes:
    _, bucket, _, _ = _config()
    try:
        body = _client().get_object(Bucket=bucket, Key=key)["Body"]
        return body.read()
    except (BotoCoreError, ClientError) as exc:
        log.error("r2 get_object failed: %s", exc)
        raise StorageUnavailableError() from exc


def public_url(key: str) -> str:
    base = os.getenv("R2_PUBLIC_BASE", "").rstrip("/")
    if not base:
        log.error("R2_PUBLIC_BASE is not set")
        raise StorageUnavailableError()
    return f"{base}/{key}"


def key_from_public_url(url: str) -> str | None:
    """The object key behind one of our public URLs, or None for any other URL.

    Conservative by design: with no public base configured nothing can be proven to be
    ours, so callers must not delete it.
    """
    base = os.getenv("R2_PUBLIC_BASE", "").rstrip("/")
    prefix = f"{base}/"
    if base and url.startswith(prefix):
        return url[len(prefix) :]
    return None


def presigned_upload_url(key: str, content_type: str, expires_in: int = 3600) -> str:
    _, bucket, _, _ = _config()
    try:
        return _client().generate_presigned_url(
            "put_object",
            Params={"Bucket": bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=expires_in,
        )
    except (BotoCoreError, ClientError) as exc:
        log.error("r2 presign failed: %s", exc)
        raise StorageUnavailableError() from exc


def content_type_for(filename: str) -> str | None:
    guessed, _ = mimetypes.guess_type(filename)
    return guessed if guessed in ALLOWED_CONTENT_TYPES else None


def head_object(key: str) -> tuple[int, str] | None:
    """(size, etag) of a stored object, or None if it does not exist."""
    _, bucket, _, _ = _config()
    try:
        head = _client().head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return None
        log.error("r2 head_object failed: %s", exc)
        raise StorageUnavailableError() from exc
    except BotoCoreError as exc:
        log.error("r2 head_object failed: %s", exc)
        raise StorageUnavailableError() from exc
    return int(head["ContentLength"]), str(head["ETag"])


def _changed() -> StorageError:
    return StorageError("the uploaded file changed while it was being checked")


def read_range(key: str, start: int, length: int, etag: str) -> bytes:
    """`length` bytes from `start`, pinned to `etag` so a swapped object is detected."""
    _, bucket, _, _ = _config()
    try:
        body = _client().get_object(
            Bucket=bucket,
            Key=key,
            Range=f"bytes={start}-{start + length - 1}",
            IfMatch=etag,
        )["Body"]
        return body.read()
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code == "InvalidRange":
            return b""  # asked past the end
        if code in ("PreconditionFailed", "412"):
            raise _changed() from exc
        log.error("r2 get_object(range) failed: %s", exc)
        raise StorageUnavailableError() from exc
    except BotoCoreError as exc:
        log.error("r2 get_object(range) failed: %s", exc)
        raise StorageUnavailableError() from exc


def hash_object(key: str, etag: str) -> tuple[str, int]:
    """(sha256 hex, byte count) of the whole object, streamed, pinned to `etag`."""
    _, bucket, _, _ = _config()
    digest = hashlib.sha256()
    total = 0
    try:
        body = _client().get_object(Bucket=bucket, Key=key, IfMatch=etag)["Body"]
        for chunk in body.iter_chunks(1024 * 1024):
            digest.update(chunk)
            total += len(chunk)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("PreconditionFailed", "412"):
            raise _changed() from exc
        log.error("r2 get_object failed: %s", exc)
        raise StorageUnavailableError() from exc
    except BotoCoreError as exc:
        log.error("r2 get_object failed: %s", exc)
        raise StorageUnavailableError() from exc
    return digest.hexdigest(), total


def copy_object(src: str, dst: str, content_type: str, etag: str) -> None:
    """Server-side copy that only succeeds if the source is still the object we checked."""
    _, bucket, _, _ = _config()
    try:
        _client().copy_object(
            Bucket=bucket,
            Key=dst,
            CopySource={"Bucket": bucket, "Key": src},
            CopySourceIfMatch=etag,
            ContentType=content_type,
            MetadataDirective="REPLACE",
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("PreconditionFailed", "412"):
            raise _changed() from exc
        log.error("r2 copy_object failed: %s", exc)
        raise StorageUnavailableError() from exc
    except BotoCoreError as exc:
        log.error("r2 copy_object failed: %s", exc)
        raise StorageUnavailableError() from exc


def delete_object(key: str) -> None:
    _, bucket, _, _ = _config()
    try:
        _client().delete_object(Bucket=bucket, Key=key)
    except (BotoCoreError, ClientError) as exc:
        log.error("r2 delete_object failed: %s", exc)
        raise StorageUnavailableError() from exc


def inspect_object(
    key: str, etag: str, size: int, content_type: str
) -> tuple[str, tuple[int, int] | None]:
    """Validate a stored upload without loading it into memory.

    Checks the file signature, enforces the pixel policy through ranged reads,
    and hashes the whole object, all pinned to `etag`. Returns (sha256, dims).
    Raises StorageError if the file is unacceptable or changed under us.
    """
    from shared.storage import imageinfo  # local: imageinfo is storage-agnostic

    prefix = read_range(key, 0, SIGNATURE_PREFIX_BYTES, etag)
    if not matches_signature(prefix, content_type):
        raise StorageError(f"file content does not match declared type: {content_type}")
    dims = imageinfo.inspect(lambda o, n: read_range(key, o, n, etag), size, content_type)
    digest, counted = hash_object(key, etag)
    if counted != size:
        raise _changed()
    return digest, dims


async def ahead_object(key: str) -> tuple[int, str] | None:
    return await asyncio.to_thread(head_object, key)


async def ainspect_object(
    key: str, etag: str, size: int, content_type: str
) -> tuple[str, tuple[int, int] | None]:
    return await asyncio.to_thread(inspect_object, key, etag, size, content_type)


async def acopy_object(src: str, dst: str, content_type: str, etag: str) -> None:
    await asyncio.to_thread(copy_object, src, dst, content_type, etag)


async def adelete_object(key: str) -> None:
    await asyncio.to_thread(delete_object, key)


async def aput_bytes(
    key: str, data: bytes, content_type: str, cache_control: str | None = None
) -> None:
    await asyncio.to_thread(put_bytes, key, data, content_type, cache_control)


async def aget_bytes(key: str) -> bytes:
    return await asyncio.to_thread(get_bytes, key)


def presigned_download_url(key: str, expires_in: int = 3600) -> str:
    _, bucket, _, _ = _config()
    try:
        return _client().generate_presigned_url(
            "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=expires_in
        )
    except (BotoCoreError, ClientError) as exc:
        log.error("r2 presign failed: %s", exc)
        raise StorageUnavailableError() from exc


__all__ = [
    "ALLOWED_CONTENT_TYPES",
    "MAX_BYTES",
    "StorageError",
    "StorageUnavailableError",
    "acopy_object",
    "adelete_object",
    "aget_bytes",
    "ahead_object",
    "ainspect_object",
    "aput_bytes",
    "content_type_for",
    "copy_object",
    "delete_object",
    "get_bytes",
    "hash_object",
    "head_object",
    "inspect_object",
    "key_from_public_url",
    "matches_signature",
    "presigned_download_url",
    "presigned_upload_url",
    "public_url",
    "put_bytes",
    "read_range",
    "storage_key",
    "storage_key_for_digest",
    "validate_upload",
]
