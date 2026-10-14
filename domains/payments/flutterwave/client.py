"""Flutterwave v4 HTTP client: the single choke point for provider calls.

Every call gets a Bearer token, a fresh X-Trace-Id (logged with the order and
payment ids so support can quote it), and, for POST, a caller-supplied
deterministic X-Idempotency-Key so a retry after a timeout cannot create a
second charge. 5xx and transport errors retry with the same key up to
`max_attempts` (the webhook path passes 1: Flutterwave itself retries and
the reconcile sweep is the backstop). A 401 refreshes the token once.

Request bodies are never logged. Stored response snapshots go through
`redact()` first.
"""

import asyncio
import json
import random
import uuid
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

import httpx2

from core.config import FlutterwaveSettings
from core.logging import get_logger
from domains.payments.flutterwave.auth import FlutterwaveTokenManager
from shared.providers import (
    ProviderAuthError,
    ProviderError,
    ProviderNotFound,
    ProviderRateLimited,
    ProviderRequestRejected,
)

log = get_logger("paintacles.payments.flutterwave")

TIMEOUT = httpx2.Timeout(10.0, connect=5.0)
DEFAULT_MAX_ATTEMPTS = 3
_BACKOFF_BASE_SECONDS = 0.5

_REDACT_KEYS = frozenset(
    {"nonce", "cvv", "pin", "otp", "authorization", "client_secret", "access_token"}
)


class FlutterwaveRequestError(ProviderRequestRejected):
    """A 4xx the caller must interpret (declines, validation, conflicts)."""

    def __init__(
        self,
        status_code: int,
        code: str,
        error_type: str,
        message: str,
        validation_errors: list[dict] | None = None,
        trace_id: str | None = None,
    ) -> None:
        super().__init__(
            f"flutterwave {status_code} {error_type} {code}: {message}", status_code, code
        )
        self.error_type = error_type
        self.message = message
        self.validation_errors = validation_errors or []
        self.trace_id = trace_id


def redact(value: Any) -> Any:
    """JSON-safe copy of a provider payload with secrets and ciphertext removed.

    Decimals (exact amounts, see _safe_json) become strings so the result can
    be stored in a JSONB column as-is.
    """
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {
            k: "[redacted]"
            if (k.lower() in _REDACT_KEYS or k.lower().startswith("encrypted_"))
            else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def _json_default(obj: object) -> float:
    if isinstance(obj, Decimal):
        as_float = float(obj)
        if Decimal(repr(as_float)) != obj:  # never send an amount that changes value
            raise ValueError(f"amount {obj} not exactly representable as JSON number")
        return as_float
    raise TypeError(f"not JSON serializable: {type(obj).__name__}")


def dumps(body: object) -> bytes:
    return json.dumps(body, default=_json_default, separators=(",", ":")).encode()


def _retry_after(response: httpx2.Response, default: float = 30.0) -> float:
    try:
        return float(response.headers.get("Retry-After", default))
    except ValueError:
        return default


def _safe_json(response: httpx2.Response) -> dict:
    # parse_float=Decimal keeps amounts exact (49.00 stays 49.00, never 48.99999).
    try:
        body = json.loads(response.text, parse_float=Decimal)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


class FlutterwaveClient:
    def __init__(
        self,
        settings: FlutterwaveSettings,
        tokens: FlutterwaveTokenManager,
        http: httpx2.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._tokens = tokens
        self._http = http or httpx2.AsyncClient()
        self._sleep = sleep

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: object | None = None,
        idempotency_key: str | None = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        context: str = "",
    ) -> dict:
        """Returns the parsed JSON envelope ({status, message, data}).

        `context` is a short non-sensitive label (e.g. "payment=<uuid>") that
        is logged next to the trace id.
        """
        method = method.upper()
        if method == "POST" and not idempotency_key:
            raise ValueError("idempotency_key is required on POST")
        if idempotency_key is not None and not 12 <= len(idempotency_key) <= 255:
            raise ValueError("idempotency_key must be 12 to 255 characters")
        content = dumps(json_body) if json_body is not None else None
        trace_id = str(uuid.uuid4())
        url = self._settings.base_url + path
        refreshed = False
        attempt = 0
        while True:
            attempt += 1
            token = await self._tokens.get_token()
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "X-Trace-Id": trace_id,
            }
            if idempotency_key:
                headers["X-Idempotency-Key"] = idempotency_key
            # Sandbox only. The loader already returns None outside sandbox; checking the
            # environment here too means a hand-built settings object cannot leak it to production.
            if self._settings.env == "sandbox" and self._settings.scenario_key:
                headers["X-Scenario-Key"] = self._settings.scenario_key
            try:
                response = await self._http.request(
                    method, url, content=content, headers=headers, timeout=TIMEOUT
                )
            except httpx2.TransportError as exc:
                log.warning(
                    "flutterwave transport error %s %s trace=%s attempt=%d %s: %s",
                    method, path, trace_id, attempt, context, type(exc).__name__,
                )  # fmt: skip
                if attempt < max_attempts:
                    await self._backoff(attempt)
                    continue
                raise ProviderError(
                    f"flutterwave transport error ({type(exc).__name__}) trace={trace_id}"
                ) from None

            status = response.status_code
            log.info(
                "flutterwave %s %s -> %d trace=%s attempt=%d %s",
                method, path, status, trace_id, attempt, context,
            )  # fmt: skip
            if status == 401 and not refreshed:
                self._tokens.invalidate()
                refreshed = True
                attempt -= 1  # the refresh retry does not consume an attempt
                continue
            if status in (401, 403):
                raise ProviderAuthError(f"flutterwave {status} trace={trace_id}")
            if status == 429:
                raise ProviderRateLimited(_retry_after(response), redact(_safe_json(response)))
            if status >= 500:
                if attempt < max_attempts:
                    await self._backoff(attempt)
                    continue
                raise ProviderError(
                    f"flutterwave {status} after {attempt} attempt(s) trace={trace_id}"
                )
            if status == 404:
                raise ProviderNotFound(f"flutterwave not found: {method} {path} trace={trace_id}")
            if status >= 400:
                error = _safe_json(response).get("error") or {}
                raise FlutterwaveRequestError(
                    status,
                    str(error.get("code", "")),
                    str(error.get("type", "")),
                    str(error.get("message", "request rejected")),
                    error.get("validation_errors")
                    if isinstance(error.get("validation_errors"), list)
                    else None,
                    trace_id,
                )
            body = _safe_json(response)
            if not body:
                raise ProviderError(f"flutterwave returned a non-JSON body trace={trace_id}")
            return body

    async def _backoff(self, attempt: int) -> None:
        delay = _BACKOFF_BASE_SECONDS * (2 ** (attempt - 1))
        await self._sleep(delay + random.uniform(0, delay / 2))
