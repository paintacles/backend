"""Notification port + SendPulse adapter (httpx2).

Vendor shape (https://sendpulse.com/integrations/api):
auth POST /oauth/access_token {grant_type: client_credentials, client_id,
client_secret} -> {access_token, token_type: Bearer, expires_in: 3600};
send POST /smtp/emails {email: {html(base64), text, subject,
from{name,email}, to[{name,email}]}} -> {result, id}.
Bearer token is cached until expiry (60s safety margin); a single retry on
401 forces a refresh. SMS rides the same account later without a new vendor.
"""

import base64
import os
import time

import httpx2

TIMEOUT = httpx2.Timeout(10.0, connect=5.0)


class NotifyError(Exception):
    pass


class EmailMessage:
    def __init__(self, to_email: str, to_name: str, subject: str, html: str, text: str) -> None:
        self.to_email = to_email
        self.to_name = to_name
        self.subject = subject
        self.html = html
        self.text = text


class NotificationPort:
    async def send_email(self, message: EmailMessage) -> str:
        """Send; returns the provider message id. Raises NotifyError."""
        raise NotImplementedError


class TestNotifier(NotificationPort):
    """Dev/test sink: records instead of sending. Never prod."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send_email(self, message: EmailMessage) -> str:
        self.sent.append(message)
        return f"test_{len(self.sent)}"


class SendPulseNotifier(NotificationPort):
    def __init__(
        self, client_id: str, client_secret: str, sender_email: str, sender_name: str
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._sender_email = sender_email
        self._sender_name = sender_name
        self._client = httpx2.AsyncClient(base_url="https://api.sendpulse.com", timeout=TIMEOUT)
        self._access_token = ""
        self._token_expires_at = 0.0

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get_token(self, *, force_refresh: bool = False) -> str:
        if not force_refresh and self._access_token and time.time() < self._token_expires_at - 60:
            return self._access_token
        try:
            response = await self._client.post(
                "/oauth/access_token",
                json={
                    "grant_type": "client_credentials",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                },
            )
        except httpx2.HTTPError as exc:
            raise NotifyError(f"sendpulse auth transport error: {exc}") from exc
        if response.status_code != 200:
            raise NotifyError(
                f"sendpulse auth failed: {response.status_code} {response.text[:300]}"
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise NotifyError("sendpulse auth returned non-JSON") from exc
        token = str(body.get("access_token", ""))
        try:
            ttl = int(body.get("expires_in", 3600))
        except TypeError, ValueError:
            ttl = 3600
        if not token:
            raise NotifyError("sendpulse auth returned no token")
        self._access_token = token
        self._token_expires_at = time.time() + max(ttl, 60)
        return token

    async def send_email(self, message: EmailMessage) -> str:
        payload = {
            "email": {
                "html": base64.b64encode(message.html.encode()).decode(),
                "text": message.text,
                "subject": message.subject,
                "from": {"name": self._sender_name, "email": self._sender_email},
                "to": [{"name": message.to_name, "email": message.to_email}],
            }
        }
        token = await self._get_token()
        try:
            response = await self._client.post(
                "/smtp/emails",
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
        except httpx2.HTTPError as exc:
            raise NotifyError(f"sendpulse transport error: {exc}") from exc
        if response.status_code == 401:
            # Token may have expired between cache check and send; refresh once.
            token = await self._get_token(force_refresh=True)
            try:
                response = await self._client.post(
                    "/smtp/emails",
                    headers={"Authorization": f"Bearer {token}"},
                    json=payload,
                )
            except httpx2.HTTPError as exc:
                raise NotifyError(f"sendpulse transport error: {exc}") from exc
        if response.status_code == 429:
            raise NotifyError("sendpulse rate limited")
        if response.status_code >= 400:
            raise NotifyError(
                f"sendpulse send failed: {response.status_code} {response.text[:300]}"
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise NotifyError("sendpulse returned non-JSON") from exc
        if not body.get("result"):
            raise NotifyError(f"sendpulse rejected: {str(body)[:300]}")
        return str(body.get("id", ""))


def notifier_from_env() -> NotificationPort:
    if os.getenv("NOTIFY_PROVIDER", "test") == "sendpulse":
        # Official OAuth2 names (Settings → API → Client credentials).
        # Legacy SENDPULSE_API_ID/SECRET still honored as fallback.
        client_id = os.getenv("SENDPULSE_CLIENT_ID", "") or os.getenv("SENDPULSE_API_ID", "")
        secret = os.getenv("SENDPULSE_CLIENT_SECRET", "") or os.getenv("SENDPULSE_API_SECRET", "")
        sender = os.getenv("SENDPULSE_SENDER_EMAIL", "")
        if not (client_id and secret and sender):
            raise NotifyError("SENDPULSE_CLIENT_ID/CLIENT_SECRET/SENDER_EMAIL must all be set")
        return SendPulseNotifier(
            client_id,
            secret,
            sender,
            os.getenv("SENDPULSE_SENDER_NAME", "Paintacles Team"),
        )
    return TestNotifier()
