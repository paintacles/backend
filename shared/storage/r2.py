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


class StorageError(Exception):
    """The upload itself is unacceptable (type, size, content). A client error."""


class StorageUnavailableError(StorageError):
    """The storage backend is misconfigured or failing. A server-side condition:
    the message is fixed and generic, details go to the log only."""

    def __init__(self) -> None:
        super().__init__("storage backend unavailable")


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


def validate_upload(data: bytes, content_type: str) -> str:
    """Returns the file extension. Rejects unknown types and oversize files."""
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise StorageError(f"content type not allowed: {content_type}")
    if len(data) > MAX_BYTES:
        raise StorageError(f"file too large: {len(data)} > {MAX_BYTES}")
    if not data:
        raise StorageError("empty file")
    if not _SIGNATURES[content_type](data):
        raise StorageError(f"file content does not match declared type: {content_type}")
    return ALLOWED_CONTENT_TYPES[content_type]


def storage_key(data: bytes, extension: str) -> str:
    digest = hashlib.sha256(data).hexdigest()
    return f"artworks/{digest}.{extension}"


def put_bytes(key: str, data: bytes, content_type: str) -> None:
    _, bucket, _, _ = _config()
    try:
        _client().put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)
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


async def aput_bytes(key: str, data: bytes, content_type: str) -> None:
    await asyncio.to_thread(put_bytes, key, data, content_type)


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
    "aget_bytes",
    "aput_bytes",
    "content_type_for",
    "get_bytes",
    "presigned_download_url",
    "presigned_upload_url",
    "public_url",
    "put_bytes",
    "storage_key",
    "validate_upload",
]
