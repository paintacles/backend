"""The one way to download a file from a URL that came from outside (a provider payload, an
admin form). https only, no credentials in the URL, a host on the allowlist, no redirects (an
allowed host cannot bounce us somewhere else) and a hard byte ceiling enforced while streaming,
so nothing larger than the ceiling is ever held in memory.

Callers decide what the allowlist and ceiling are and map the two failures: a rejection is
permanent (trying again will not change it), a transient error may clear up.
"""

from collections.abc import Collection
from urllib.parse import urlsplit

import httpx2

DEFAULT_TIMEOUT = httpx2.Timeout(20.0, connect=5.0)


class FetchError(Exception):
    """Base for both outcomes, for callers that treat any failed download alike."""


class FetchRejected(FetchError):
    """The download can never work: host not allowed, too large, the source says no."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class FetchTransient(FetchError):
    """The source or the network failed in a way a later attempt may fix."""


def _declared_length(response: httpx2.Response) -> int | None:
    """Content-Length when it is a number. The header is the source's claim, not a fact: a
    malformed one is ignored and the streaming byte count below stays the real limit."""
    try:
        return int(response.headers.get("content-length") or "")
    except ValueError:
        return None


async def fetch(
    url: str,
    *,
    allowed_hosts: Collection[str],
    max_bytes: int,
    timeout: httpx2.Timeout = DEFAULT_TIMEOUT,
) -> tuple[bytes, str]:
    """Returns (body, content type without parameters; empty when the source sent none)."""
    host = https_host(url)
    if host is None or host not in allowed_hosts:
        raise FetchRejected("host_not_allowed", "the host is not allowed")
    try:
        async with (
            httpx2.AsyncClient(follow_redirects=False, timeout=timeout) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code >= 500 or response.status_code == 429:
                raise FetchTransient(f"source answered {response.status_code}")
            if response.status_code != 200:
                raise FetchRejected("source_unavailable", f"source answered {response.status_code}")
            declared = _declared_length(response)
            if declared is not None and declared > max_bytes:
                raise FetchRejected("too_large", "the file is too large")
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise FetchRejected("too_large", "the file is too large")
                chunks.append(chunk)
            content_type = response.headers.get("content-type", "").split(";")[0].strip()
    except httpx2.HTTPError as exc:
        raise FetchTransient(type(exc).__name__) from exc
    return b"".join(chunks), content_type


def https_host(url: str) -> str | None:
    """The lowercase host of an https URL without credentials, else None."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != "https" or parts.username or parts.password or not parts.hostname:
        return None
    return parts.hostname.lower()
