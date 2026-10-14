"""OAuth2 client-credentials token manager for Flutterwave v4.

Tokens last 10 minutes. One manager per process caches the token and
refreshes when 60 seconds or less remain; an asyncio.Lock makes refresh
single-flight so concurrent callers at expiry trigger one token request.
Serverless note: the cache is per instance and cold starts fetch a fresh
token. That is cheap and deliberate (no shared cache to secure or expire).
The token and client secret are never logged or put in exceptions.
"""

import asyncio
import time
from collections.abc import Callable

import httpx2

from core.config import FlutterwaveSettings
from shared.providers import ProviderAuthError, ProviderError

REFRESH_MARGIN_SECONDS = 60.0
_TIMEOUT = httpx2.Timeout(10.0, connect=5.0)


class FlutterwaveTokenManager:
    def __init__(
        self,
        settings: FlutterwaveSettings,
        http: httpx2.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._http = http or httpx2.AsyncClient()
        self._clock = clock
        self._lock = asyncio.Lock()
        self._token: str | None = None
        self._expires_at = 0.0
        self.fetch_count = 0  # observable for tests and ops

    def _valid(self) -> bool:
        return self._token is not None and self._clock() < self._expires_at - REFRESH_MARGIN_SECONDS

    async def get_token(self) -> str:
        if self._valid():
            return self._token  # type: ignore[return-value]
        async with self._lock:
            if self._valid():  # another waiter refreshed while we queued
                return self._token  # type: ignore[return-value]
            await self._refresh()
            return self._token  # type: ignore[return-value]

    def invalidate(self) -> None:
        """Drop the cached token (after a 401); the next call refreshes."""
        self._token = None
        self._expires_at = 0.0

    async def _refresh(self) -> None:
        try:
            response = await self._http.post(
                self._settings.token_url,
                data={
                    "client_id": self._settings.client_id,
                    "client_secret": self._settings.client_secret,
                    "grant_type": "client_credentials",
                },
                timeout=_TIMEOUT,
            )
        except httpx2.HTTPError as exc:
            raise ProviderError(f"flutterwave token request failed: {type(exc).__name__}") from None
        if response.status_code in (400, 401, 403):
            raise ProviderAuthError(f"flutterwave rejected credentials ({response.status_code})")
        if response.status_code >= 400:
            raise ProviderError(f"flutterwave token endpoint error ({response.status_code})")
        try:
            body = response.json()
            token = str(body["access_token"])
            ttl = float(body.get("expires_in", 600))
        except ValueError, KeyError, TypeError:
            raise ProviderError("flutterwave token response malformed") from None
        self._token = token
        self._expires_at = self._clock() + ttl
        self.fetch_count += 1
