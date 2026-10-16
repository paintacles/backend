"""SQLAlchemy column type that encrypts on write and decrypts on read.

Services and routers see plain strings; the database only ever holds ciphertext
(core/crypto.py). The column label is bound as AAD. Encrypted columns cannot be
filtered or sorted on: look rows up by another key.
"""

from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from core.crypto import decrypt_field, encrypt_field


class EncryptedText(TypeDecorator):
    impl = Text
    cache_ok = True

    def __init__(self, label: str, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.label = label

    def process_bind_param(self, value: str | None, dialect: object) -> str | None:
        return None if value is None else encrypt_field(value, self.label)

    def process_result_value(self, value: str | None, dialect: object) -> str | None:
        return None if value is None else decrypt_field(value, self.label)
