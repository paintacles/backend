"""Field-level encryption for personal data at rest (AES-256-GCM).

Format: "v1:<key_id>:<base64(nonce + ciphertext)>". The first configured key encrypts and
every configured key can decrypt, so rotating means adding a new first key and leaving
the old one in place until a re-encrypt pass has run. The column label is bound as
additional authenticated data, so a ciphertext copied into another column does not
decrypt there.
"""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core.config import pii_encryption_keys

PREFIX = "v1:"
_NONCE_BYTES = 12


class DecryptionError(Exception):
    """The value is not decryptable with any configured key. Never carries the value."""


def is_encrypted(value: str) -> bool:
    """Return True if the value begins with the encryption version prefix.

    :param value: Candidate string to inspect for encryption prefix.
    :return: True if the string starts with the encryption version prefix.
    """
    return value.startswith(PREFIX)


def encrypt_field(plaintext: str, label: str) -> str:
    """Encrypt a plaintext string using AES-GCM with authenticated label.

    :param plaintext: Sensitive string to encrypt at rest.
    :param label: Column label bound as additional authenticated data.
    :return: Serialized versioned ciphertext token.
    """
    key_id, key = pii_encryption_keys()[0]
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode(), label.encode())
    return f"{PREFIX}{key_id}:{base64.b64encode(nonce + ciphertext).decode()}"


def decrypt_field(token: str, label: str) -> str:
    """Decrypt an encrypted field token using AES-GCM and verified label.

    :param token: Versioned ciphertext token to decrypt.
    :param label: Column label bound as additional authenticated data.
    :return: Decrypted plaintext string.
    """
    if not is_encrypted(token):
        raise DecryptionError("value is not encrypted")
    try:
        key_id, _, encoded = token[len(PREFIX) :].partition(":")
        blob = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise DecryptionError("malformed ciphertext") from None
    keys = dict(pii_encryption_keys())
    key = keys.get(key_id)
    if key is None:
        raise DecryptionError("unknown key id")
    try:
        return (
            AESGCM(key).decrypt(blob[:_NONCE_BYTES], blob[_NONCE_BYTES:], label.encode()).decode()
        )
    except InvalidTag:
        raise DecryptionError("ciphertext does not authenticate") from None
