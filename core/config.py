"""App configuration (stdlib only — no third-party import at module load).

Full settings (pydantic-settings) come with the first vertical slice.
"""

import base64
import ipaddress
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from core.env_file import load_env_file

# Local runs read `.env` here, before anything below is resolved. Deployment variables always
# win, and production never opens the file (core/env_file.py), so this changes nothing where
# settings come from the platform.
load_env_file()


def getenv(name: str, default: str = "") -> str:
    """Retrieve an environment variable value, falling back to a default if unset.

    :param name: Environment variable key.
    :param default: Default string value when key is missing or unset.
    :return: Environment variable string or default.
    """
    return os.getenv(name, default)


DATABASE_URL = getenv("DATABASE_URL", "postgresql+asyncpg://localhost/paintacles")
if DATABASE_URL.startswith("postgresql://"):
    # Providers (e.g. Neon) hand out the plain scheme; our async engine
    # needs the asyncpg driver qualifier.
    DATABASE_URL = "postgresql+asyncpg://" + DATABASE_URL[len("postgresql://") :]

DB_CONNECT_ARGS: dict[str, Any] = {}
if "sslmode=" in DATABASE_URL or "channel_binding=" in DATABASE_URL:
    # asyncpg takes `ssl`, not libpq keywords (`sslmode`, `channel_binding`)
    # — translate them here so provider URLs connect in every environment.
    # Preserve the specific sslmode (e.g. 'require', 'prefer') if present,
    # because passing `ssl=True` forces CERT_REQUIRED and breaks providers
    # using self-signed or private CA chains with `sslmode=require`.
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    scheme, netloc, path, query, fragment = urlsplit(DATABASE_URL)
    parsed_params = parse_qsl(query)
    sslmode_val = next((v for k, v in parsed_params if k == "sslmode"), None)
    params = [(k, v) for k, v in parsed_params if k not in ("sslmode", "channel_binding")]
    DATABASE_URL = urlunsplit((scheme, netloc, path, urlencode(params), fragment))
    DB_CONNECT_ARGS = {"ssl": sslmode_val if sslmode_val is not None else True}


class ConfigError(RuntimeError):
    """Missing or unsafe configuration. Messages name variables, never values."""


# What ENV may say, and what each spelling means. Every guard asks app_env() instead of
# comparing the raw string, so "prod" or "Production" cannot slip past a check that only
# knew "production". An unknown value is refused outright: a typo on a production host
# must stop the boot, not quietly turn every production guard off.
_ENV_ALIASES = {
    "production": "production",
    "prod": "production",
    "staging": "staging",
    "stage": "staging",
    "local": "local",
    "dev": "local",
    "development": "local",
    "test": "test",
    "testing": "test",
}


def app_env(environ: Mapping[str, str] | None = None) -> str:
    """The canonical environment: production | staging | local | test.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: Canonical environment name string.
    """
    env_map = os.environ if environ is None else environ
    raw = (env_map.get("ENV") or "local").strip().lower()
    try:
        return _ENV_ALIASES[raw]
    except KeyError:
        raise ConfigError(
            "ENV must be one of: production (prod), staging, local (dev, development), test"
        ) from None


def is_production(environ: Mapping[str, str] | None = None) -> bool:
    """Check if the active environment is production.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: True if environment resolves to 'production'.
    """
    return app_env(environ) == "production"


ENV = app_env()

# Currencies the storefront can charge. USD is the base: catalog prices and provider
# costs are USD. The others are derived from the USD price with an admin-set rate
# (shared/fx.py) and are only offered while that rate is fresh.
SUPPORTED_CURRENCIES: frozenset[str] = frozenset({"USD", "EUR", "GBP", "NGN"})

# --- Redis (task queue and rate limits) -----------------------------------------
# One Redis serves both. TASK_BROKER_URL is the single setting: the task queue uses
# it, and the rate limiter reuses it (rate_limit_storage). Everything that needs the
# URL asks this module, so the default and the parsing live in exactly one place.
DEFAULT_BROKER_URL = "redis://localhost:6379/0"
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})
_REDIS_SCHEMES = ("redis", "rediss")


def broker_url() -> str:
    """The task queue's Redis URL (local default when unset).

    :return: Resolved Redis broker URL string.
    """
    return getenv("TASK_BROKER_URL").strip() or DEFAULT_BROKER_URL


def _redis_identity(url: str) -> tuple | None:
    """What makes two Redis URLs the same server: scheme (TLS or not), credentials,
    host, port and database number. Spelling differences (host case, a trailing
    slash, an omitted default port or `/0`) do not matter. None if not a Redis URL.

    :param url: Redis connection URL string to parse.
    :return: Normalized identity tuple or None if scheme is unrecognized.
    """
    from urllib.parse import unquote, urlsplit

    parts = urlsplit(url.strip())
    if parts.scheme not in _REDIS_SCHEMES or not parts.hostname:
        return None
    return (
        parts.scheme,
        unquote(parts.username or ""),
        unquote(parts.password or ""),
        parts.hostname.lower(),
        parts.port or 6379,
        (parts.path.strip("/") or "0"),
    )


def _is_shared_redis(url: str) -> bool:
    """A Redis URL to a real host. A loopback one (the .env.example default) cannot
    be shared by separate serverless instances, and on one machine memory is exact.

    :param url: Redis URL string to test.
    :return: True if host is non-loopback and recognizable as external Redis.
    """
    identity = _redis_identity(url)
    return identity is not None and identity[3] not in _LOOPBACK_HOSTS


def rate_limit_storage() -> tuple[str, str]:
    """Where rate-limit counters live: (uri, source). An empty uri means memory.

    Setting TASK_BROKER_URL alone is enough: the counters share the task queue's
    Redis when it is a redis:// or rediss:// URL to a real host (see _is_shared_redis).
    RATE_LIMIT_STORAGE_URI is only for a *different* Redis (it wins when it differs)
    or `memory://` to force per-process counters. If it names the same Redis as the
    broker, in any spelling, the two settings are one and the broker is the source.
    `source` names the variable used, never its value (URLs carry passwords).

    :return: Tuple of (storage_uri, configuration_source_variable_name).
    """
    explicit = getenv("RATE_LIMIT_STORAGE_URI").strip()
    broker = getenv("TASK_BROKER_URL").strip()
    broker_usable = bool(broker) and _is_shared_redis(broker)
    if explicit:
        if broker_usable and _redis_identity(explicit) == _redis_identity(broker):
            return broker, "TASK_BROKER_URL"
        return explicit, "RATE_LIMIT_STORAGE_URI"
    if broker_usable:
        return broker, "TASK_BROKER_URL"
    return "", "memory"


# --- Payment provider ---------------------------------------------------------
PAYMENT_PROVIDER = getenv("PAYMENT_PROVIDER", "test")  # test | flutterwave


@dataclass(frozen=True)
class FlutterwaveSettings:
    env: str
    base_url: str
    token_url: str
    client_id: str
    client_secret: str = field(repr=False)
    encryption_keys: tuple[str, ...] = field(repr=False)
    webhook_secret: str = field(repr=False)
    redirect_url: str | None  # optional: sent on charges only when configured
    scenario_key: str | None  # sandbox-only X-Scenario-Key; always None in production


_FLW_BASE_URLS = {
    "sandbox": "https://developersandbox-api.flutterwave.com",
    "production": "https://api.flutterwave.com",
}
_FLW_TOKEN_URL = "https://idp.flutterwave.com/realms/flutterwave/protocol/openid-connect/token"
# FLUTTERWAVE_ENV follows the same pairing as ENV: dev is sandbox, prod is production.
_FLW_MODE_ALIASES = {
    "sandbox": "sandbox",
    "dev": "sandbox",
    "development": "sandbox",
    "production": "production",
    "prod": "production",
}


def flutterwave_mode(environ: Mapping[str, str] | None = None) -> str:
    """sandbox | production, from FLUTTERWAVE_ENV (default sandbox).

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: Canonical Flutterwave mode string ('sandbox' or 'production').
    """
    env_map = os.environ if environ is None else environ
    raw = (env_map.get("FLUTTERWAVE_ENV") or "sandbox").strip().lower()
    try:
        return _FLW_MODE_ALIASES[raw]
    except KeyError:
        raise ConfigError(
            "FLUTTERWAVE_ENV must be 'sandbox' (dev) or 'production' (prod)"
        ) from None


def flutterwave_env_conflict(environ: Mapping[str, str] | None = None) -> str | None:
    """Does FLUTTERWAVE_ENV agree with ENV? None when they pair up (production with
    production, everything else with sandbox), else a message naming both settings.

    The two directions are not equally bad, and callers treat them differently: ENV=production
    on sandbox credentials approves fake charges (refused at boot and at load), while a
    non-production ENV on production credentials moves real money from a dev box (loud
    boot warning).

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: Human-readable warning description if environments conflict, or None.
    """
    env_map = os.environ if environ is None else environ
    env, mode = app_env(env_map), flutterwave_mode(env_map)
    if env == "production" and mode != "production":
        return "FLUTTERWAVE_ENV=sandbox with ENV=production: real customers would get fake charges"
    if env != "production" and mode == "production":
        return f"FLUTTERWAVE_ENV=production with ENV={env}: this environment would move real money"
    return None


def load_flutterwave_settings(environ: Mapping[str, str] | None = None) -> FlutterwaveSettings:
    """Resolve and validate Flutterwave settings for FLUTTERWAVE_ENV.

    Fails fast and closed: every missing variable is named in one error, and a
    production app refuses sandbox credentials, so it can never silently approve fake
    charges. The reverse (production credentials outside production) loads, because
    that is a warning at boot (flutterwave_env_conflict), not a reason to stop a dev box.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: Validated immutable FlutterwaveSettings configuration instance.
    """
    env_map = os.environ if environ is None else environ

    def get(name: str) -> str:
        """Fetch and strip a string configuration value from the environment map.

        :param name: Variable key to look up.
        :return: Stripped string value or empty string.
        """
        return env_map.get(name, "").strip()

    mode = flutterwave_mode(env_map)
    if is_production(env_map) and mode != "production":
        raise ConfigError("FLUTTERWAVE_ENV=sandbox is not allowed when ENV=production")

    prefix = f"FLUTTERWAVE_{mode.upper()}_"
    names = {
        "client_id": prefix + "CLIENT_ID",
        "client_secret": prefix + "CLIENT_SECRET",
        "encryption_keys": prefix + "ENCRYPTION_KEYS",
        "webhook_secret": prefix + "WEBHOOK_SECRET",
    }
    missing = [name for name in names.values() if not get(name)]
    if missing:
        raise ConfigError("missing Flutterwave settings: " + ", ".join(missing))

    keys = tuple(k.strip() for k in get(names["encryption_keys"]).split(",") if k.strip())
    for key in keys:
        try:
            size = len(base64.b64decode(key, validate=True))
        except ValueError:
            raise ConfigError(f"{names['encryption_keys']} must be base64") from None
        if size not in (16, 24, 32):
            raise ConfigError(f"{names['encryption_keys']} must decode to a 16/24/32 byte AES key")

    # Optional: whether v4 needs a return URL depends on the integration. When set it is
    # server-configured only (never client supplied) and must be https.
    redirect_url = get("FLUTTERWAVE_REDIRECT_URL") or None
    if (
        redirect_url is not None
        and not redirect_url.startswith("https://")
        and not (mode == "sandbox" and redirect_url.startswith("http://localhost"))
    ):
        raise ConfigError("FLUTTERWAVE_REDIRECT_URL must be https")

    return FlutterwaveSettings(
        env=mode,
        base_url=_FLW_BASE_URLS[mode],
        token_url=_FLW_TOKEN_URL,
        client_id=get(names["client_id"]),
        client_secret=get(names["client_secret"]),
        encryption_keys=keys,
        webhook_secret=get(names["webhook_secret"]),
        redirect_url=redirect_url,
        scenario_key=(get("FLUTTERWAVE_SANDBOX_SCENARIO_KEY") or None)
        if mode == "sandbox"
        else None,
    )


def assert_payment_provider_safe(environ: Mapping[str, str] | None = None) -> None:
    """Startup guard: no TestProvider in production; Flutterwave must be fully configured.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    """
    env_map = os.environ if environ is None else environ
    provider = (env_map.get("PAYMENT_PROVIDER") or "test").lower()
    if provider == "test":
        if is_production(env_map):
            raise ConfigError("PAYMENT_PROVIDER=test is not allowed when ENV=production")
        return
    if provider != "flutterwave":
        raise ConfigError("PAYMENT_PROVIDER must be 'test' or 'flutterwave'")
    load_flutterwave_settings(env_map)


# --- Order hold, FX, shipping, PII keys ------------------------------------------------
# Each setting is parsed on demand and fails closed: an unparseable value raises
# ConfigError instead of silently becoming a default that moves money.


def _env_int(name: str, default: int, low: int, high: int) -> int:
    """Parse and validate an integer from an environment variable within bounds.

    :param name: Environment variable name.
    :param default: Default integer value when unset.
    :param low: Minimum permissible value (inclusive).
    :param high: Maximum permissible value (inclusive).
    :return: Validated integer value.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be an integer") from None
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}")
    return value


def _env_decimal(name: str, default: str, low: str, high: str) -> Decimal:
    """Parse and validate a Decimal from an environment variable within bounds.

    :param name: Environment variable name.
    :param default: Default decimal string value when unset.
    :param low: Minimum permissible value string (inclusive).
    :param high: Maximum permissible value string (inclusive).
    :return: Validated Decimal value.
    """
    raw = os.environ.get(name, "").strip() or default
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ConfigError(f"{name} must be a number") from None
    if not value.is_finite() or not Decimal(low) <= value <= Decimal(high):
        raise ConfigError(f"{name} must be between {low} and {high}")
    return value


def order_hold_minutes() -> int:
    """How long a paid order waits before it goes to print (0 = no hold)."""
    return _env_int("ORDER_HOLD_MINUTES", 60, 0, 1440)


def gift_reminder_hours() -> int:
    """Hours a gift order may wait for the owner, after its refund hold, before the owner is
    reminded, and the gap between one reminder and the next while it still waits."""
    return _env_int("GIFT_REMINDER_HOURS", 6, 1, 168)


def gift_reminder_max() -> int:
    """How many reminders one gift order gets in all. After the last the order waits in the
    review queue without more email."""
    return _env_int("GIFT_REMINDER_MAX", 4, 1, 20)


def gift_recipient_delay_hours() -> int:
    """Hours after a gift is delivered before its recipient gets the one "have you received
    it?" email."""
    return _env_int("GIFT_RECIPIENT_DELAY_HOURS", 24, 0, 168)


def gift_email_keep_days() -> int:
    """Days after the order is placed at which a gift recipient's email address is dropped if it
    was never used (the order was never paid, the gift was never delivered, or the email never
    went out)."""
    return _env_int("GIFT_EMAIL_KEEP_DAYS", 90, 7, 365)


def gift_audit_days() -> int:
    """Days a gift recipient's email address is kept in its audit record after it leaves the
    order (used, suppressed, cancelled, refunded or expired). The daily purge deletes it then."""
    return _env_int("GIFT_AUDIT_DAYS", 90, 1, 3650)


def cart_abandon_days() -> int:
    """Days of no activity after which an active cart with items is marked abandoned. Its items
    are kept and the cart comes back when the customer next asks for a cart."""
    return _env_int("CART_ABANDON_DAYS", 30, 1, 365)


CART_REMINDER_LATE_HOURS = 72


def cart_reminder_hours() -> int:
    """Hours a cart must sit untouched before the customer gets one reminder about it. Always
    sooner than the abandon sweep, or the cart would be gone before the reminder."""
    hours = _env_int("CART_REMINDER_HOURS", 48, 1, 720)
    if hours >= cart_abandon_days() * 24:
        raise ConfigError("CART_REMINDER_HOURS must be less than CART_ABANDON_DAYS in hours")
    return hours


def promotion_max_days() -> int:
    """The longest a promotion (or a coupon issued from one) may run, in days. Always under 90:
    the database refuses a window of 90 days or more whatever this says."""
    return _env_int("PROMOTION_MAX_DAYS", 89, 1, 89)


def review_window_days() -> int:
    """Days after delivery in which a customer may review what they bought."""
    return _env_int("REVIEW_WINDOW_DAYS", 60, 1, 365)


def review_edit_days() -> int:
    """Days after submitting in which a customer may edit their review, once."""
    return _env_int("REVIEW_EDIT_DAYS", 14, 1, 90)


def visitor_country_header() -> str:
    """The header the shop's edge network writes with the visitor's two-letter country."""
    return os.environ.get("VISITOR_COUNTRY_HEADER", "").strip() or "CF-IPCountry"


def review_request_delay_days() -> int:
    """Days after delivery before the "how was it" email goes out."""
    return _env_int("REVIEW_REQUEST_DELAY_DAYS", 7, 0, 60)


def review_reminder_day() -> int:
    """Days after delivery at which the one reminder goes out. Always inside the review window
    and after the first request, or it would never be sent."""
    day = _env_int("REVIEW_REMINDER_DAY", 30, 1, 90)
    if day <= review_request_delay_days() or day >= review_window_days():
        raise ConfigError("REVIEW_REMINDER_DAY must fall after the request and inside the window")
    return day


def review_filter_min_count() -> int:
    """Approved reviews a product needs before its rating can be filtered or sorted on, so one
    five-star review does not outrank a thousand good ones."""
    return _env_int("REVIEW_FILTER_MIN_COUNT", 3, 1, 100)


def wishlist_max_items() -> int:
    """Most variants one customer may keep on their wishlist."""
    return _env_int("WISHLIST_MAX_ITEMS", 100, 1, 500)


def wishlist_digest_max_items() -> int:
    """Items shown in the weekly availability email; the rest sit behind "see all"."""
    return _env_int("WISHLIST_DIGEST_MAX_ITEMS", 6, 1, 20)


def wishlist_digest_batch() -> int:
    """Customers emailed per hourly digest run, so a large audience spreads over the window."""
    return _env_int("WISHLIST_DIGEST_BATCH", 500, 10, 5000)


def spec_token_minutes() -> int:
    """How long a customer has to confirm the size and options before moving a saved item to
    the cart."""
    return _env_int("WISHLIST_SPEC_TOKEN_MINUTES", 30, 5, 120)


def company_postal_address() -> str:
    """The sender's postal address, one line, for the footer of promotional email (the law
    requires one). Empty when unset; production with Brevo refuses to boot without it."""
    return " ".join(os.environ.get("COMPANY_POSTAL_ADDRESS", "").split())[:300]


def min_charge_usd_minor() -> int:
    """The least an order's items may come to after a discount (USD minor units): a promotion
    never takes an order below it, so no sale reaches zero and none falls under what the card
    processor will charge. Set it to the processor's minimum."""
    return _env_int("MIN_CHARGE_USD_MINOR", 50, 1, 10_000)


def promotion_hold_hours() -> int:
    """How long an unpaid order keeps the place its promotion took (against the caps and a
    coupon) before it is given back. The order stays payable; paying it takes the place again
    if one is still free."""
    return _env_int("PROMOTION_HOLD_HOURS", 24, 1, 168)


def reward_settle_days() -> int:
    """How long after delivery an order has to stand (not refunded) before it counts toward a
    loyalty reward: the defect window. Rewards are for customers who kept what they bought."""
    return _env_int("REWARD_SETTLE_DAYS", 30, 0, 365)


def customer_access_minutes() -> int:
    """Lifetime of a customer access token; the refresh token renews it."""
    return _env_int("CUSTOMER_ACCESS_MINUTES", 15, 1, 1440)


def refresh_token_days() -> int:
    """A refresh token (and its session) lapses after this many days without use."""
    return _env_int("REFRESH_TOKEN_DAYS", 30, 1, 365)


def admin_access_minutes() -> int:
    """Lifetime of an admin access token in minutes.

    :return: Minutes before an admin access token expires.
    """
    return _env_int("ADMIN_ACCESS_MINUTES", 15, 1, 120)


def admin_session_hours() -> int:
    """An admin session lapses after this many idle hours (each refresh renews it).

    :return: Hours an admin session remains valid without activity.
    """
    return _env_int("ADMIN_SESSION_HOURS", 12, 1, 24 * 14)


def admin_invite_hours() -> int:
    """Hours an admin invitation token remains valid before expiring.

    :return: Invitation validity window in hours.
    """
    return _env_int("ADMIN_INVITE_HOURS", 72, 1, 24 * 14)


def admin_base_url(environ: Mapping[str, str] | None = None) -> str:
    """Where the admin console lives; invite and reset links point here. Defaults to /admin
    under the storefront, so it only needs setting when the console is on its own host.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: Fully qualified base URL for the admin frontend.
    """
    env_map = os.environ if environ is None else environ
    raw = (env_map.get("ADMIN_BASE_URL") or "").strip().rstrip("/")
    return raw or f"{frontend_base_url(environ)}/admin"


def api_base_url(environ: Mapping[str, str] | None = None) -> str:
    """Where this API is reachable from the internet. Optional: it is only needed for the
    one-click unsubscribe header on optional emails, which mail clients POST to. Empty means
    those emails go without the header (their body link still works). https outside local/test.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: Fully qualified base URL for this API, or empty string if unset.
    """
    env_map = os.environ if environ is None else environ
    raw = (env_map.get("API_BASE_URL") or "").strip().rstrip("/")
    if raw and app_env(env_map) not in ("local", "test") and not raw.startswith("https://"):
        raise ConfigError("API_BASE_URL must use https outside local and test")
    return raw


# Origins no legitimate pattern for the shop's own hosts may match. A pattern that does is
# a wildcard in disguise, and with credentialed CORS that would let any site call the API.
_FOREIGN_ORIGIN_PROBES = (
    "https://attacker.example",
    "http://attacker.example",
    "https://attacker.example.com",
    # Hosts where anyone can register a subdomain. A pattern that matches one (`...\.pages\.dev`
    # without the project name) hands the API to a stranger's site.
    "https://attacker.pages.dev",
    "https://attacker.vercel.app",
    "https://attacker.workers.dev",
    "https://attacker.netlify.app",
    "https://attacker.github.io",
    "https://attacker.onrender.com",
)


def cors_origin_regex(environ: Mapping[str, str] | None = None) -> str | None:
    """Origin pattern for hosts that change per deploy (a frontend's preview URLs), or None.

    Opt-in with CORS_ALLOW_REGEX (1/true/yes), in production too: that is how a frontend preview
    is tried against live data, and the deploys it needs cannot be listed in CORS_ORIGINS ahead of
    time. The pattern comes from CORS_ORIGIN_REGEX and must match the entire origin (Starlette uses
    fullmatch). One that also matches a foreign or shared-hosting host is refused, and in
    production it must be https. It adds to CORS_ORIGINS and does not replace it."""
    env_map = os.environ if environ is None else environ
    if (env_map.get("CORS_ALLOW_REGEX") or "").strip().lower() not in ("1", "true", "yes"):
        return None
    pattern = (env_map.get("CORS_ORIGIN_REGEX") or "").strip()
    if not pattern:
        raise ConfigError("CORS_ORIGIN_REGEX is required when CORS_ALLOW_REGEX is on")
    try:
        compiled = re.compile(pattern)
    except re.error:
        raise ConfigError("CORS_ORIGIN_REGEX is not a valid regular expression") from None
    if any(compiled.fullmatch(probe) for probe in _FOREIGN_ORIGIN_PROBES):
        raise ConfigError("CORS_ORIGIN_REGEX matches foreign hosts: anchor it to your own domain")
    if is_production(env_map) and not pattern.startswith("https://"):
        raise ConfigError("CORS_ORIGIN_REGEX must start with https:// when ENV is production")
    return pattern


def assert_cors_regex_safe(environ: Mapping[str, str] | None = None) -> None:
    """Startup guard: the preview-origin pattern, when on, is tight (and https in production)."""
    cors_origin_regex(environ)


def admin_allowed_networks(
    environ: Mapping[str, str] | None = None,
) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """`ADMIN_ALLOWED_IPS`: comma-separated addresses or CIDR ranges the admin API accepts
    requests from. Empty means no restriction. A bad entry raises ValueError."""
    env_map = os.environ if environ is None else environ
    raw = (env_map.get("ADMIN_ALLOWED_IPS") or "").strip()
    return [
        ipaddress.ip_network(part.strip(), strict=False) for part in raw.split(",") if part.strip()
    ]


def refund_guard_min_units() -> int:
    """Sales (faded over time) a product needs before its refund rate can hold it back."""
    return _env_int("REFUND_GUARD_MIN_UNITS", 10, 1, 100_000)


def refund_guard_min_percent() -> int:
    """Refund rate, in percent, a product must reach before it is held back from recommendations."""
    return _env_int("REFUND_GUARD_MIN_PERCENT", 15, 1, 100)


def refund_guard_multiple() -> int:
    """...and it must also be this many times the catalog's average refund rate."""
    return _env_int("REFUND_GUARD_MULTIPLE", 3, 1, 100)


def notify_alert_threshold() -> int:
    """Failed emails within an hour at which the health sweep raises an error-level alert."""
    return _env_int("NOTIFY_ALERT_THRESHOLD", 5, 1, 10_000)


def search_log_retention_days() -> int:
    """How long the anonymous per-day search term counts are kept before the daily purge."""
    return _env_int("SEARCH_LOG_RETENTION_DAYS", 90, 1, 730)


def sync_warning_retention_days() -> int:
    """How long a sync warning that has been marked read is kept before the daily purge.
    Unread warnings are never purged."""
    return _env_int("SYNC_WARNING_RETENTION_DAYS", 180, 1, 3650)


def email_verify_hours() -> int:
    """Hours an email verification token remains valid.

    :return: Expiration window in hours.
    """
    return _env_int("EMAIL_VERIFY_HOURS", 24, 1, 168)


def password_reset_minutes() -> int:
    """Minutes a password reset token remains valid before expiring.

    :return: Expiration window in minutes.
    """
    return _env_int("PASSWORD_RESET_MINUTES", 60, 5, 1440)


def require_verified_email() -> bool:
    """Checkout needs a confirmed email address (default on).

    :return: True if checkout requires a verified customer email.
    """
    return os.getenv("REQUIRE_VERIFIED_EMAIL", "true").strip().lower() not in ("0", "false", "no")


def frontend_base_url(environ: Mapping[str, str] | None = None) -> str:
    """Where the storefront lives: emailed links (verify email, reset password) point here.
    Local and test default to localhost; anywhere else it must be set and use https.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: Normalized storefront base URL string.
    """
    env_map = os.environ if environ is None else environ
    raw = (env_map.get("FRONTEND_BASE_URL") or "").strip().rstrip("/")
    env = app_env(env_map)
    if not raw:
        if env in ("local", "test"):
            return "http://localhost:3000"
        raise ConfigError("FRONTEND_BASE_URL is required when ENV is not local or test")
    if env not in ("local", "test") and not raw.startswith("https://"):
        raise ConfigError("FRONTEND_BASE_URL must use https outside local and test")
    return raw


def indexnow_key(environ: Mapping[str, str] | None = None) -> str:
    """IndexNow API key used for notifying search engines of live product URL updates.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: IndexNow key string, or empty string if unconfigured.
    """
    env_map = os.environ if environ is None else environ
    return (env_map.get("INDEXNOW_KEY") or "").strip()


def image_rendition_widths() -> tuple[int, ...]:
    """Widths (px) product images are resized to, smallest first (IMAGE_RENDITION_WIDTHS,
    comma separated). An image is never enlarged: only widths below its own are made, plus the
    largest width at most its own.

    :return: Sorted tuple of integer rendition widths.
    """
    raw = os.environ.get("IMAGE_RENDITION_WIDTHS", "").strip() or "320,640,1024,1600"
    try:
        widths = sorted({int(part) for part in raw.split(",") if part.strip()})
    except ValueError:
        raise ConfigError("IMAGE_RENDITION_WIDTHS must be comma separated integers") from None
    if not widths or len(widths) > 8 or widths[0] < 64 or widths[-1] > 4000:
        raise ConfigError("IMAGE_RENDITION_WIDTHS needs 1 to 8 widths between 64 and 4000")
    return tuple(widths)


def image_max_source_bytes() -> int:
    """Maximum byte size allowed for an uploaded source image.

    :return: Size limit in bytes.
    """
    return _env_int("IMAGE_MAX_SOURCE_BYTES", 25 * 1024 * 1024, 1024 * 1024, 200 * 1024 * 1024)


def image_max_pixels() -> int:
    """Decoded pixel ceiling for a product image (a small file can still decode to gigabytes).

    :return: Maximum decoded pixel count.
    """
    return _env_int("IMAGE_MAX_PIXELS", 20_000_000, 1_000_000, 400_000_000)


def fx_max_age_hours() -> int:
    """A rate older than this makes its currency unavailable (never a stale price).

    :return: Maximum allowable foreign exchange rate age in hours.
    """
    return _env_int("FX_MAX_AGE_HOURS", 72, 1, 24 * 30)


def shipping_max_age_hours() -> int:
    """Saved Printify shipping rates older than this are not used as a fallback.

    :return: Maximum allowable cached shipping rate age in hours.
    """
    return _env_int("SHIPPING_MAX_AGE_HOURS", 72, 1, 24 * 30)


def shipping_markup_percent() -> Decimal:
    """Percentage added to the provider's shipping price (default 20).

    :return: Shipping markup percentage as a Decimal.
    """
    return _env_decimal("SHIPPING_MARKUP_PERCENT", "20", "0", "100")


def bulk_min_units() -> int:
    """Units in one admin-created order at which it becomes a bulk order (default 20, the
    threshold of the print provider's shipping discount).

    :return: The minimum unit count for a bulk order.
    """
    return _env_int("BULK_MIN_UNITS", 20, 2, 1000)


def bulk_max_units() -> int:
    """Most units one bulk order may hold (default 1000); never below the bulk minimum.

    :return: The unit ceiling for a bulk order.
    """
    return max(_env_int("BULK_MAX_UNITS", 1000, 20, 10000), bulk_min_units())


def _bulk_tax_table() -> dict[str, Decimal]:
    """BULK_COST_TAX_PERCENT parsed ("US:6,DEFAULT:6"): the estimate of the tax the print
    provider charges on the cost of an order, per destination country. `DEFAULT` is required so
    every destination has an answer; a malformed entry fails at boot rather than at the first
    order."""
    raw = os.environ.get("BULK_COST_TAX_PERCENT", "").strip() or "US:6,DEFAULT:6"
    table: dict[str, Decimal] = {}
    for part in raw.split(","):
        if not part.strip():
            continue
        country, sep, percent = part.partition(":")
        country = country.strip().upper()
        if not sep or not country:
            raise ConfigError("BULK_COST_TAX_PERCENT entries must look like US:6")
        try:
            value = Decimal(percent.strip())
        except InvalidOperation:
            raise ConfigError("BULK_COST_TAX_PERCENT percentages must be numbers") from None
        if not value.is_finite() or not Decimal(0) <= value <= Decimal(30):
            raise ConfigError("BULK_COST_TAX_PERCENT percentages must be between 0 and 30")
        table[country] = value
    if "DEFAULT" not in table:
        raise ConfigError("BULK_COST_TAX_PERCENT must include a DEFAULT entry")
    return table


def bulk_cost_tax_percent(country: str) -> Decimal:
    """Estimated percentage of an order's cost that the print provider charges as tax, for this
    destination country (falls back to DEFAULT). Printify's tax cannot be simulated, so this is
    an estimate to be corrected from the tax recorded on real orders.

    :param country: Two-letter destination country code.
    :return: The percentage as a Decimal.
    """
    table = _bulk_tax_table()
    return table.get(country.upper(), table["DEFAULT"])


def bulk_blocked_print_provider_ids() -> frozenset[str]:
    """Print provider ids a bulk order refuses (default "99", Printify Choice, whose real
    manufacturer the seller does not pick and which showed no bulk discount).

    :return: The blocked provider ids, as strings.
    """
    raw = os.environ.get("BULK_BLOCKED_PRINT_PROVIDER_IDS")
    raw = "99" if raw is None else raw
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def bulk_retire_after_days() -> int:
    """Days after an admin-created order is fulfilled or cancelled that its event product and
    the stored design file addresses are deleted (default 7).

    :return: The retirement delay in days.
    """
    return _env_int("BULK_RETIRE_AFTER_DAYS", 7, 1, 90)


def bulk_payment_reminder_days() -> int:
    """Days an admin-created order may wait for its buyer's payment before the buyer gets the
    one reminder email (default 3).

    :return: The reminder delay in days.
    """
    return _env_int("BULK_PAYMENT_REMINDER_DAYS", 3, 1, 60)


def shipping_quote_timeout_seconds() -> Decimal:
    """Timeout in seconds for requesting real-time shipping quotes from provider.

    :return: Timeout duration in seconds as Decimal.
    """
    return _env_decimal("SHIPPING_QUOTE_TIMEOUT_SECONDS", "3", "0.5", "10")


def shipping_quote_cache_seconds() -> int:
    """TTL in seconds for caching computed shipping quotes.

    :return: Cache TTL duration in seconds.
    """
    return _env_int("SHIPPING_QUOTE_CACHE_SECONDS", 300, 0, 900)


def free_shipping_at_usd_minor() -> int:
    """USD subtotal (minor units) at or above which shipping is free; 0 = never.

    :return: Threshold amount in USD cents, or 0.
    """
    return _env_int("FREE_SHIPPING_AT_USD_MINOR", 0, 0, 100_000_000)


_DEV_PII_KEY = base64.b64encode(b"paintacles-dev-only-pii-key-0001").decode()


def pii_encryption_keys(environ: Mapping[str, str] | None = None) -> tuple[tuple[str, bytes], ...]:
    """Ordered (key_id, key) pairs from PII_ENCRYPTION_KEYS ("id:base64,id2:base64").

    The first key encrypts; every key decrypts, so keys rotate without downtime. In
    local and test environments an unset variable falls back to a fixed development
    key; anywhere else it is a startup error (see assert_pii_key_safe).

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: Tuple of (key_id, key_bytes) pairs.
    """
    env_map = os.environ if environ is None else environ
    raw = (env_map.get("PII_ENCRYPTION_KEYS") or "").strip()
    env = app_env(env_map)
    if not raw:
        if env in ("local", "test"):
            return (("dev", base64.b64decode(_DEV_PII_KEY)),)
        raise ConfigError("PII_ENCRYPTION_KEYS is required when ENV is not local or test")
    keys: list[tuple[str, bytes]] = []
    for part in raw.split(","):
        key_id, sep, encoded = part.strip().partition(":")
        if not sep or not key_id or not encoded:
            raise ConfigError("PII_ENCRYPTION_KEYS entries must look like id:base64key")
        try:
            key = base64.b64decode(encoded, validate=True)
        except ValueError:
            raise ConfigError("PII_ENCRYPTION_KEYS keys must be base64") from None
        if len(key) != 32:
            raise ConfigError("PII_ENCRYPTION_KEYS keys must decode to 32 bytes")
        if any(key_id == existing for existing, _ in keys):
            raise ConfigError("PII_ENCRYPTION_KEYS key ids must be unique")
        keys.append((key_id, key))
    return tuple(keys)


def assert_frontend_url_safe(environ: Mapping[str, str] | None = None) -> None:
    """Startup guard: emailed links must not point at nothing (or at plain http).

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    """
    frontend_base_url(environ)


def assert_pii_key_safe(environ: Mapping[str, str] | None = None) -> None:
    """Startup guard: refuse to boot outside local/test without valid PII keys.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    """
    pii_encryption_keys(environ)
