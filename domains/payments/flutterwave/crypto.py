"""Field-level AES-256-GCM encryption for Flutterwave v4 card payloads.

Flutterwave decrypts with the same dashboard key, using the 12 character
alphanumeric nonce as the GCM IV (no associated data). Every field of one
payment-method (or PIN) request shares one nonce, sent in plaintext beside
the ciphertexts. Plaintext only ever lives in the arguments of these
functions: no module state, no caching, no logging.
"""

import base64
import secrets
import string

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_LENGTH = 12
_ALPHABET = string.ascii_letters + string.digits


class EncryptionError(Exception):
    """Raised for bad keys/inputs. Messages never include plaintext."""


class AESEncryptor:
    def __init__(self, encryption_key_b64: str) -> None:
        try:
            key = base64.b64decode(encryption_key_b64, validate=True)
        except ValueError:
            raise EncryptionError("encryption key is not valid base64") from None
        if len(key) not in (16, 24, 32):
            raise EncryptionError("encryption key must decode to 16, 24 or 32 bytes")
        self._aead = AESGCM(key)

    @staticmethod
    def generate_nonce() -> str:
        return "".join(secrets.choice(_ALPHABET) for _ in range(NONCE_LENGTH))

    def encrypt(self, plain_text: str, nonce: str) -> str:
        if not plain_text:
            raise EncryptionError("plain_text is required")
        if len(nonce) != NONCE_LENGTH or not nonce.isascii() or not nonce.isalnum():
            raise EncryptionError("nonce must be 12 alphanumeric characters")
        cipher = self._aead.encrypt(nonce.encode(), plain_text.encode(), None)
        return base64.b64encode(cipher).decode()

    def encrypt_card(
        self, card_number: str, expiry_month: str, expiry_year: str, cvv: str
    ) -> dict[str, str]:
        """Returns the `card` object for POST /payment-methods."""
        nonce = self.generate_nonce()
        return {
            "nonce": nonce,
            "encrypted_card_number": self.encrypt(card_number, nonce),
            "encrypted_expiry_month": self.encrypt(expiry_month, nonce),
            "encrypted_expiry_year": self.encrypt(expiry_year, nonce),
            "encrypted_cvv": self.encrypt(cvv, nonce),
        }

    def encrypt_pin(self, pin: str) -> dict[str, str]:
        """Returns the `pin` object for PUT /charges/{id} authorization."""
        nonce = self.generate_nonce()
        return {"nonce": nonce, "encrypted_pin": self.encrypt(pin, nonce)}
