"""SQLAlchemy column type that encrypts on write and decrypts on read.

Services and routers see plain strings; the database only ever holds ciphertext
(core/crypto.py). The column label is bound as AAD. Encrypted columns cannot be
filtered or sorted on: look rows up by another key.
"""

from typing import Any

from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator, TypeEngine

from core.crypto import decrypt_field, encrypt_field


class EncryptedText(TypeDecorator[str]):
    """SQLAlchemy column type that transparently encrypts strings on write and decrypts on read."""

    impl: type[TypeEngine[Any]] | TypeEngine[Any] = Text
    cache_ok: bool | None = True
    label: str

    def __init__(self, label: str, *args: object, **kwargs: object) -> None:
        """Bind column label as authenticated data for encryption.

        :param label: Column identifier bound as additional authenticated data (AAD).
        """
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.label = label

    def process_bind_param(self, value: str | None, dialect: object) -> str | None:
        """Encrypt plaintext before writing to storage.

        :param value: Plaintext string to encrypt, or None.
        :param dialect: Active database dialect.
        :return: Ciphertext token or None.
        """
        return None if value is None else encrypt_field(value, self.label)

    def process_result_value(self, value: str | None, dialect: object) -> str | None:
        """Decrypt ciphertext after reading from storage.

        :param value: Stored ciphertext token to decrypt, or None.
        :param dialect: Active database dialect.
        :return: Plaintext string or None.
        """
        return None if value is None else decrypt_field(value, self.label)
