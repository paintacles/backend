"""Authentication primitives: Argon2id passwords, JWT access tokens.

Principles: fail closed (invalid/expired credentials deny, never degrade),
distinct customer/admin roles, no plaintext secrets. Argon2 is CPU-heavy by
design, so blocking calls stay out of the event loop — async callers use the
`a*` variants, which run in worker threads.
"""

import asyncio
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHash, VerifyMismatchError
from pydantic import BaseModel


class Role(StrEnum):
    CUSTOMER = "customer"
    ADMIN = "admin"
    AGENT = "agent"


class AgentScope(StrEnum):
    CATALOG_READ = "catalog:read"
    REVIEWS_READ = "reviews:read"
    CART_READ = "cart:read"
    CART_WRITE = "cart:write"
    WISHLIST_READ = "wishlist:read"
    WISHLIST_WRITE = "wishlist:write"
    ADDRESSES_READ = "addresses:read"
    QUOTES_READ = "quotes:read"
    CHECKOUT_CREATE = "checkout:create"
    CHECKOUT_PAY = "checkout:pay"
    ORDERS_READ = "orders:read"
    ORDERS_CANCEL = "orders:cancel"


@dataclass(frozen=True)
class ScopeMetadata:
    scope: AgentScope
    name: str
    description: str
    category: str


SCOPE_REGISTRY: dict[AgentScope, ScopeMetadata] = {
    AgentScope.CATALOG_READ: ScopeMetadata(
        scope=AgentScope.CATALOG_READ,
        name="Catalog Read",
        description="Browse products, variants, pricing, specifications, and categories",
        category="Catalog",
    ),
    AgentScope.REVIEWS_READ: ScopeMetadata(
        scope=AgentScope.REVIEWS_READ,
        name="Reviews Read",
        description="Read customer ratings and verified purchase reviews",
        category="Catalog",
    ),
    AgentScope.CART_READ: ScopeMetadata(
        scope=AgentScope.CART_READ,
        name="Cart Read",
        description="View active shopping cart contents, line breakdown, and subtotal",
        category="Cart & Wishlist",
    ),
    AgentScope.CART_WRITE: ScopeMetadata(
        scope=AgentScope.CART_WRITE,
        name="Cart Write",
        description="Add, modify, and remove cart items, promo codes, and gift packaging",
        category="Cart & Wishlist",
    ),
    AgentScope.WISHLIST_READ: ScopeMetadata(
        scope=AgentScope.WISHLIST_READ,
        name="Wishlist Read",
        description="View saved wishlist items and variants",
        category="Cart & Wishlist",
    ),
    AgentScope.WISHLIST_WRITE: ScopeMetadata(
        scope=AgentScope.WISHLIST_WRITE,
        name="Wishlist Write",
        description="Save products to wishlist and move items from wishlist to cart",
        category="Cart & Wishlist",
    ),
    AgentScope.ADDRESSES_READ: ScopeMetadata(
        scope=AgentScope.ADDRESSES_READ,
        name="Addresses Read",
        description="View saved customer shipping addresses and delivery profiles",
        category="Checkout",
    ),
    AgentScope.QUOTES_READ: ScopeMetadata(
        scope=AgentScope.QUOTES_READ,
        name="Quotes Read",
        description="Calculate live shipping rates, taxes, discounts, and order totals",
        category="Checkout",
    ),
    AgentScope.CHECKOUT_CREATE: ScopeMetadata(
        scope=AgentScope.CHECKOUT_CREATE,
        name="Checkout Create",
        description="Create pending orders and generate payment review and approval links",
        category="Checkout",
    ),
    AgentScope.CHECKOUT_PAY: ScopeMetadata(
        scope=AgentScope.CHECKOUT_PAY,
        name="Checkout Pay",
        description="Authorize payment charges using saved customer cards within spend caps",
        category="Checkout",
    ),
    AgentScope.ORDERS_READ: ScopeMetadata(
        scope=AgentScope.ORDERS_READ,
        name="Orders Read",
        description="View past order history, line items, and live shipment tracking links",
        category="Orders",
    ),
    AgentScope.ORDERS_CANCEL: ScopeMetadata(
        scope=AgentScope.ORDERS_CANCEL,
        name="Orders Cancel",
        description="Cancel pending pre-production orders and process automatic refunds",
        category="Orders",
    ),
}


SCOPE_DEPENDENCIES: dict[AgentScope, set[AgentScope]] = {
    AgentScope.CHECKOUT_PAY: {
        AgentScope.CHECKOUT_CREATE,
        AgentScope.ADDRESSES_READ,
        AgentScope.QUOTES_READ,
        AgentScope.CART_WRITE,
        AgentScope.CART_READ,
        AgentScope.CATALOG_READ,
    },
    AgentScope.CHECKOUT_CREATE: {
        AgentScope.ADDRESSES_READ,
        AgentScope.QUOTES_READ,
        AgentScope.CART_WRITE,
        AgentScope.CART_READ,
        AgentScope.CATALOG_READ,
    },
    AgentScope.CART_WRITE: {
        AgentScope.CART_READ,
        AgentScope.CATALOG_READ,
    },
    AgentScope.WISHLIST_WRITE: {
        AgentScope.WISHLIST_READ,
        AgentScope.CATALOG_READ,
    },
    AgentScope.ORDERS_CANCEL: {
        AgentScope.ORDERS_READ,
    },
}


def expand_scopes(requested_scopes: set[str | AgentScope] | list[str | AgentScope]) -> set[str]:
    """Expand requested scopes with all prerequisite base scopes according to SCOPE_DEPENDENCIES via transitive closure."""
    resolved: set[str] = set()
    frontier: list[str] = []
    for s in requested_scopes:
        val = s.value if isinstance(s, AgentScope) else str(s)
        resolved.add(val)
        frontier.append(val)

    while frontier:
        curr = frontier.pop()
        try:
            scope_enum = AgentScope(curr)
        except ValueError:
            continue
        for dep in SCOPE_DEPENDENCIES.get(scope_enum, set()):
            dep_val = dep.value
            if dep_val not in resolved:
                resolved.add(dep_val)
                frontier.append(dep_val)

    return resolved


_ph = PasswordHasher(time_cost=3, memory_cost=65_536, parallelism=4, hash_len=32)

ALGORITHM = "HS256"


def _secret_key() -> str:
    """Return configured SECRET_KEY after verifying minimum length."""
    key = os.getenv("SECRET_KEY", "")
    if not key:
        raise RuntimeError("SECRET_KEY is not set — refusing to sign tokens")
    if len(key.encode()) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 bytes — refusing weak secret")
    return key


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError, InvalidHash:
        return False


async def ahash_password(password: str) -> str:
    """Asynchronously hash a plaintext password off the main event loop thread."""
    return await asyncio.to_thread(hash_password, password)


async def averify_password(password_hash: str, password: str) -> bool:
    """Asynchronously verify a password hash off the main event loop thread."""
    return await asyncio.to_thread(verify_password, password_hash, password)


class TokenPayload(BaseModel):
    sub: str
    role: Role
    jti: str
    exp: datetime
    sid: str | None = None  # the customer session this token belongs to (None for admins)


class InvalidTokenError(Exception):
    """Token is malformed, mis-signed, or carries an unknown role."""


class ExpiredTokenError(InvalidTokenError):
    """Token signature is valid but past its expiry."""


def issue_token(
    subject: str | uuid.UUID,
    role: Role,
    expires_in: timedelta | None = None,
    session_id: str | uuid.UUID | None = None,
) -> str:
    now = datetime.now(UTC)
    lifetime = expires_in or timedelta(minutes=int(os.getenv("JWT_EXPIRE_MINUTES", "60")))
    claims: dict[str, object] = {
        "sub": str(subject),
        "role": role.value,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + lifetime,
    }
    if session_id is not None:
        claims["sid"] = str(session_id)
    return jwt.encode(claims, _secret_key(), algorithm=ALGORITHM)


def verify_token(token: str) -> TokenPayload:
    """Decode and validate a JWT bearer token, returning its parsed payload."""
    try:
        data = jwt.decode(
            token,
            _secret_key(),
            algorithms=[ALGORITHM],
            options={"require": ["sub", "role", "exp", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise ExpiredTokenError("token has expired") from exc
    except jwt.PyJWTError as exc:
        raise InvalidTokenError(f"token rejected: {exc}") from exc
    try:
        role = Role(data["role"])
    except ValueError as exc:
        raise InvalidTokenError(f"unknown role: {data['role']!r}") from exc
    return TokenPayload(
        sub=data["sub"], role=role, jti=data["jti"], exp=data["exp"], sid=data.get("sid")
    )
