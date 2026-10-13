"""Notification port + SendPulse adapter (httpx2).

Vendor shape (pinned from https://sendpulse.com/integrations/api/smtp):
auth POST /oauth/access_token {grant_type, client_id, client_secret} →
{access_token}; send POST /smtp/emails {email: {html(base64), text,
subject, from{name,email}, to[{name,email}]}} → {result, id}.
SMS rides the same account later (bulk-sms) without a new vendor.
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
        self._token = ""
        self._token_expires_at = 0.0

    async def _token(self) -> str:
        if self._token and time.time() < self._token_expires_at - 60:
            return self._token
        response = await self._client.post(
            "/oauth/access_token",
            json={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
        )
        if response.status_code != 200:
            raise NotifyError(f"sendpulse auth failed: {response.status_code}")
        body = response.json()
        self._token = str(body.get("access_token", ""))
        self._token_expires_at = time.time() + int(body.get("expires_in", 3600))
        if not self._token:
            raise NotifyError("sendpulse auth returned no token")
        return self._token

    async def send_email(self, message: EmailMessage) -> str:
        token = await self._token()
        response = await self._client.post(
            "/smtp/emails",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "email": {
                    "html": base64.b64encode(message.html.encode()).decode(),
                    "text": message.text,
                    "subject": message.subject,
                    "from": {"name": self._sender_name, "email": self._sender_email},
                    "to": [{"name": message.to_name, "email": message.to_email}],
                }
            },
        )
        if response.status_code == 429:
            raise NotifyError("sendpulse rate limited")
        if response.status_code >= 400:
            raise NotifyError(
                f"sendpulse send failed: {response.status_code} {response.text[:300]}"
            )
        body = response.json()
        if not body.get("result"):
            raise NotifyError(f"sendpulse rejected: {str(body)[:300]}")
        return str(body.get("id", ""))


def notifier_from_env() -> NotificationPort:
    if os.getenv("NOTIFY_PROVIDER", "test") == "sendpulse":
        client_id = os.getenv("SENDPULSE_API_ID", "")
        secret = os.getenv("SENDPULSE_API_SECRET", "")
        sender = os.getenv("SENDPULSE_SENDER_EMAIL", "")
        if not (client_id and secret and sender):
            raise NotifyError("SENDPULSE_API_ID/SECRET/SENDER_EMAIL must all be set")
        return SendPulseNotifier(
            client_id, secret, sender, os.getenv("SENDPULSE_SENDER_NAME", "Paintacles")
        )
    return TestNotifier()
