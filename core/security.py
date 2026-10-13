"""Auth roles. Storefront and admin principals are distinct (principles)."""

from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "customer"
    ADMIN = "admin"
