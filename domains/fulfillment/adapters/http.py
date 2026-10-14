"""Shared HTTP plumbing for POD adapters (httpx2).

Every call: explicit timeout, raw request/response snapshot on failure,
429 → ProviderRateLimited with the provider's own Retry-After.
"""

import httpx2

from shared.providers import ProviderAuthError, ProviderNotFound, ProviderRateLimited

TIMEOUT = httpx2.Timeout(10.0, connect=5.0)


def _retry_after(response: httpx2.Response, default: float = 30.0) -> float:
    try:
        return float(response.headers.get("Retry-After", default))
    except ValueError:
        return default


async def request(
    client: httpx2.AsyncClient, method: str, url: str, **kwargs: object
) -> httpx2.Response:
    response = await client.request(method, url, timeout=TIMEOUT, **kwargs)  # type: ignore[arg-type]
    if response.status_code == 429:
        raise ProviderRateLimited(_retry_after(response), _safe_body(response))
    if response.status_code in (401, 403):
        raise ProviderAuthError(f"{response.status_code}: {response.text[:300]}")
    if response.status_code == 404:
        raise ProviderNotFound(f"not found: {method} {url}")
    if response.status_code == 400 and "Order ID is not valid" in response.text:
        # Printify returns 400 (not 404) for malformed order ids.
        raise ProviderNotFound(f"not found: {method} {url}")
    if response.status_code >= 400:
        from shared.providers import ProviderError

        raise ProviderError(f"{response.status_code}: {response.text[:500]}")
    return response


def _safe_body(response: httpx2.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {"text": response.text[:500]}
    return body if isinstance(body, dict) else {"body": body}
