"""Sentry event scrubbing: card data and credentials never leave the process.

Defence in depth for the card routes. Three layers:
- init options in main.py: no request bodies, no local variables, no PII;
- this `before_send` hook, which drops anything that slipped through;
- SecretStr on card fields (see domains/payments/providers.py).
"""

from typing import Any

from sentry_sdk.types import Event, Hint

from core.logging import redact

FILTERED = "[Filtered]"

_SENSITIVE_KEYS = frozenset(
    {
        "card",
        "card_number",
        "number",
        "cvv",
        "cvc",
        "pin",
        "otp",
        "nonce",
        "password",
        "authorization",
        "cookie",
        "set-cookie",
        "secret",
        "client_secret",
        "access_token",
        "refresh_token",
        "new_password",
        "current_password",
        "token",
        "x-task-secret",
        "flutterwave-signature",
        "x-pfy-signature",
        "phone",
        "phone_enc",
        "line1",
        "line2",
        "postal_code",
        "shipping_address",
    }
)


def _sensitive(key: object) -> bool:
    text = str(key).lower()
    return text in _SENSITIVE_KEYS or text.startswith("encrypted_")


def _walk(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: (FILTERED if _sensitive(k) else _walk(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk(v) for v in value]
    return value


def scrub_event(event: Event, hint: Hint | None = None) -> Event | None:
    """before_send hook. Returns the event with request bodies, frame variables and
    sensitive keys removed. Never raises (a scrub bug must not drop error reports).

    :param event: The raw Sentry error event dictionary.
    :param hint: Optional metadata dictionary accompanying the error report.
    :return: Sanitized event payload ready for transmission, or None.
    """
    _ = hint
    try:
        request = event.get("request")
        if isinstance(request, dict):
            request.pop("data", None)
            request.pop("cookies", None)
            request.pop("query_string", None)
            if isinstance(request.get("url"), str):
                request["url"] = redact(request["url"])
        for exc in (event.get("exception") or {}).get("values") or []:
            for frame in (exc.get("stacktrace") or {}).get("frames") or []:
                frame.pop("vars", None)
        for key in ("request", "extra", "contexts", "breadcrumbs", "user"):
            if key in event:
                event[key] = _walk(event[key])
    except Exception:  # noqa: BLE001 - scrubbing must never lose the error report
        event.pop("request", None)
        event.pop("extra", None)
    return event
