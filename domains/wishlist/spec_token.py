"""Proof that a customer was shown a specific variant at a specific price.

Moving a saved item to the cart needs a token from the preview, bound to the customer, the
variant and a hash of what the preview displayed (title, options, price, currency). A client
that skips the preview, or whose preview went stale, cannot move the item: that is what stops a
size picked by mistake from being bought unseen. Signed with a key derived from SECRET_KEY under
its own domain string, so it can never be mistaken for an unsubscribe or login token.
"""

import base64
import hashlib
import hmac
import json
import os
import time
import uuid

from core.config import spec_token_minutes

_DOMAIN = b"paintacles/wishlist-spec/v1:"


def _key() -> bytes:
    secret = os.getenv("SECRET_KEY", "")
    if len(secret.encode()) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 bytes: refusing to sign tokens")
    return hashlib.sha256(_DOMAIN + secret.encode()).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def spec_hash(title: str, options: dict, price_minor: int | None, currency: str) -> str:
    """Stable digest of exactly what the customer sees on the confirmation screen."""
    canonical = json.dumps(
        {"t": title, "o": options, "p": price_minor, "c": currency},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:32]


def issue(
    customer_id: uuid.UUID, variant_id: uuid.UUID, digest: str, now: float | None = None
) -> str:
    expires = int((time.time() if now is None else now) + spec_token_minutes() * 60)
    body = json.dumps({"c": str(customer_id), "v": str(variant_id), "h": digest, "e": expires})
    raw = body.encode()
    return f"{_b64(raw)}.{_b64(hmac.new(_key(), raw, hashlib.sha256).digest())}"


def read(
    token: str, customer_id: uuid.UUID, variant_id: uuid.UUID, now: float | None = None
) -> str | None:
    """The spec hash the token vouches for, or None when it is forged, expired, or was issued
    for another customer or variant."""
    try:
        body_part, _, sig_part = token.partition(".")
        raw, sig = _unb64(body_part), _unb64(sig_part)
        if not hmac.compare_digest(sig, hmac.new(_key(), raw, hashlib.sha256).digest()):
            return None
        claims = json.loads(raw)
        if claims["c"] != str(customer_id) or claims["v"] != str(variant_id):
            return None
        if claims["e"] < (time.time() if now is None else now):
            return None
        return str(claims["h"])
    except ValueError, KeyError, TypeError:
        return None
