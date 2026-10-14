"""App configuration (stdlib only — no third-party import at module load).

Full settings (pydantic-settings) come with the first vertical slice.
"""

import os


def getenv(name: str, default: str = "") -> str:
    return os.getenv(name, default)


DATABASE_URL = getenv("DATABASE_URL", "postgresql+asyncpg://localhost/paintacles")
if DATABASE_URL.startswith("postgresql://"):
    # Providers (e.g. Neon) hand out the plain scheme; our async engine
    # needs the asyncpg driver qualifier.
    DATABASE_URL = "postgresql+asyncpg://" + DATABASE_URL[len("postgresql://"):]

DB_CONNECT_ARGS: dict = {}
if "sslmode=" in DATABASE_URL or "channel_binding=" in DATABASE_URL:
    # asyncpg takes `ssl`, not libpq keywords (`sslmode`, `channel_binding`)
    # — translate them here so provider URLs connect in every environment.
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    scheme, netloc, path, query, fragment = urlsplit(DATABASE_URL)
    params = [(k, v) for k, v in parse_qsl(query) if k not in ("sslmode", "channel_binding")]
    DATABASE_URL = urlunsplit((scheme, netloc, path, urlencode(params), fragment))
    DB_CONNECT_ARGS = {"ssl": True}
API_V1_PREFIX = getenv("API_V1_PREFIX", "/api/v1")
ENV = getenv("ENV", "local")

# Currencies the storefront can charge. USD only: pricing tables in
# domains/orders/pricing.py are USD-scale integers and the PSP integration is
# scoped to USD. Widening this requires per-currency pricing first.
SUPPORTED_CURRENCIES: frozenset[str] = frozenset({"USD"})
