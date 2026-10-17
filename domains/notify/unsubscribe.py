"""Signed unsubscribe tokens for optional emails.

A token names one customer and one optional category and is signed with a key derived from
SECRET_KEY, so it cannot be forged or pointed at another customer or category. It carries no
expiry on purpose: an unsubscribe link in an old email must keep working, and all it can do is
switch an optional category off (never on), so a leaked token cannot hurt the customer.
"""

import base64
import hashlib
import hmac
import os
import uuid

from shared.notify_templates import CATEGORY_DEFAULTS

_DOMAIN = b"paintacles/email-unsubscribe/v1:"


def _key() -> bytes:
    secret = os.getenv("SECRET_KEY", "")
    if len(secret.encode()) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 bytes: refusing to sign links")
    return hashlib.sha256(_DOMAIN + secret.encode()).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(customer_id: uuid.UUID, category: str) -> str:
    if category not in CATEGORY_DEFAULTS:
        raise ValueError(f"not an optional category: {category}")
    body = f"{customer_id}.{category}".encode()
    return f"{_b64(body)}.{_b64(hmac.new(_key(), body, hashlib.sha256).digest())}"


def read_token(token: str) -> tuple[uuid.UUID, str] | None:
    """The (customer, category) a token names, or None for anything not signed by us."""
    try:
        body_part, _, sig_part = token.partition(".")
        body, sig = _unb64(body_part), _unb64(sig_part)
        if not hmac.compare_digest(sig, hmac.new(_key(), body, hashlib.sha256).digest()):
            return None
        customer, _, category = body.decode().partition(".")
        if category not in CATEGORY_DEFAULTS:
            return None
        return uuid.UUID(customer), category
    except ValueError:
        return None


def link_for_page(customer_id: uuid.UUID, category: str) -> str:
    """The storefront page a person lands on from the email body link."""
    from core.config import frontend_base_url

    return f"{frontend_base_url()}/unsubscribe?token={make_token(customer_id, category)}"


def link_for_one_click(customer_id: uuid.UUID, category: str) -> str | None:
    """The API URL a mail client POSTs to (List-Unsubscribe-Post), or None when the API's public
    address is not configured."""
    from core.config import api_base_url

    base = api_base_url()
    if not base:
        return None
    return f"{base}/api/v1/email/unsubscribe?token={make_token(customer_id, category)}"
