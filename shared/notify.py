"""Notification port + Brevo adapter (httpx2).

Vendor shape (https://developers.brevo.com/reference/send-transac-email):
auth via `api-key` header (key from SMTP & API settings page);
send POST /v3/smtp/email {sender{name,email}, to[{email,name}], subject,
htmlContent(raw HTML), textContent, tags} -> 201 {messageId}.
No token dance: the key is static until revoked. 429 = rate limit;
400 body carries {code, message}.
"""

import os
import re
from collections.abc import Mapping

import httpx2

TIMEOUT = httpx2.Timeout(10.0, connect=5.0)


class NotifyError(Exception):
    pass


class NotifyPermanentError(NotifyError):
    """The provider refused for a reason a retry cannot change (bad key, no credits, account
    suspended). The task records it and stops instead of spending its retries."""


def mask_email(address: str) -> str:
    """`alice@example.com` -> `a***@example.com`: enough to tell two failures apart in an
    operator's list without keeping anyone's address."""
    local, sep, domain = address.partition("@")
    if not sep:
        return "***"
    return f"{local[:1]}***@{domain}"


class EmailMessage:
    def __init__(
        self,
        to_email: str,
        to_name: str,
        subject: str,
        html: str,
        text: str,
        unsubscribe_url: str | None = None,
    ) -> None:
        self.to_email = to_email
        self.to_name = to_name
        self.subject = subject
        self.html = html
        self.text = text
        # Set on optional mail: becomes the List-Unsubscribe (one-click) headers.
        self.unsubscribe_url = unsubscribe_url


class NotificationPort:
    async def send_email(self, message: EmailMessage) -> str:
        """Send; returns the provider message id. Raises NotifyError."""
        raise NotImplementedError

    async def aclose(self) -> None:
        """Release the provider connection. The sender is built per task, so the task closes it."""


class TestNotifier(NotificationPort):
    """Dev/test sink: records instead of sending. Never prod."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send_email(self, message: EmailMessage) -> str:
        self.sent.append(message)
        return f"test_{len(self.sent)}"


def _brevo_error_code(response: httpx2.Response) -> str:
    """Brevo's machine code for a failed send (`invalid_parameter`, ...), else `unknown`."""
    try:
        code = response.json().get("code")
    except ValueError, AttributeError:
        return "unknown"
    text = re.sub(r"[^a-z0-9_]", "_", str(code or "").lower())[:40].strip("_")
    return text or "unknown"


class BrevoNotifier(NotificationPort):
    def __init__(self, api_key: str, sender_email: str, sender_name: str) -> None:
        self._api_key = api_key
        self._sender_email = sender_email
        self._sender_name = sender_name
        self._client = httpx2.AsyncClient(base_url="https://api.brevo.com", timeout=TIMEOUT)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def send_email(self, message: EmailMessage) -> str:
        payload: dict = {
            "sender": {"name": self._sender_name, "email": self._sender_email},
            "to": [{"email": message.to_email, "name": message.to_name}],
            "subject": message.subject,
            "htmlContent": message.html,
            "textContent": message.text,
            "tags": ["paintacles"],
        }
        if message.unsubscribe_url and message.unsubscribe_url.startswith("https://"):
            # RFC 8058 one-click: mail clients show an unsubscribe button and POST to the URL.
            payload["headers"] = {
                "List-Unsubscribe": f"<{message.unsubscribe_url}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            }
        try:
            response = await self._client.post(
                "/v3/smtp/email",
                headers={"api-key": self._api_key, "accept": "application/json"},
                json=payload,
            )
        except httpx2.HTTPError as exc:
            raise NotifyError(f"brevo transport error: {exc}") from exc
        if response.status_code == 401:
            raise NotifyPermanentError("brevo auth failed: invalid api key")
        if response.status_code == 402:
            raise NotifyPermanentError("brevo quota exhausted: not enough email credits")
        if response.status_code == 403:
            raise NotifyPermanentError("brevo refused the account: permission denied")
        if response.status_code == 429:
            raise NotifyError("brevo rate limited")
        if response.status_code >= 400:
            # Status and Brevo's error code only: the body can echo the recipient or the message.
            raise NotifyError(
                f"brevo send failed: {response.status_code} {_brevo_error_code(response)}"
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise NotifyError("brevo returned non-JSON") from exc
        message_id = str(body.get("messageId", "")) if isinstance(body, dict) else ""
        if not message_id:
            raise NotifyError("brevo returned no message id")
        return message_id


def assert_notifier_safe(environ: Mapping[str, str] | None = None) -> None:
    """Startup guard: production must send real email. Verification and password-reset links
    travel by email, so a silent test sink would lock every new customer out of checkout."""
    from core.config import ConfigError, is_production

    env_map = os.environ if environ is None else environ
    provider = (env_map.get("NOTIFY_PROVIDER") or "test").lower()
    if provider == "test":
        if is_production(env_map):
            raise ConfigError("NOTIFY_PROVIDER=test is not allowed when ENV=production")
        return
    if provider != "brevo":
        raise ConfigError("NOTIFY_PROVIDER must be 'test' or 'brevo'")
    if not (env_map.get("BREVO_API_KEY") and env_map.get("BREVO_SENDER_EMAIL")):
        raise ConfigError("BREVO_API_KEY and BREVO_SENDER_EMAIL must be set for brevo")


def notifier_from_env() -> NotificationPort:
    provider = os.getenv("NOTIFY_PROVIDER", "test")
    if provider == "sendpulse":
        raise NotifyError("sendpulse was replaced by brevo: set NOTIFY_PROVIDER=brevo")
    if provider == "brevo":
        api_key = os.getenv("BREVO_API_KEY", "")
        sender = os.getenv("BREVO_SENDER_EMAIL", "")
        if not (api_key and sender):
            raise NotifyError("BREVO_API_KEY/SENDER_EMAIL must all be set")
        return BrevoNotifier(
            api_key,
            sender,
            os.getenv("BREVO_SENDER_NAME", "Paintacles Team"),
        )
    return TestNotifier()
