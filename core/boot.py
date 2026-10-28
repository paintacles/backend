"""Boot-time environment check: refuse to start production half-configured, say so in dev.

One pass over every setting the app cannot run safely without. In production any problem
stops the boot, all of them listed at once so a deploy is fixed in one round. Everywhere else
the same problems are logged as warnings and the app starts, because a dev box rarely has
every integration wired up. Messages name variables and never print their values.

Run by every entrypoint (the API in main.py, the worker in workers/taskiq_app.py). It runs
once per process; passing `environ` (tests) always runs.
"""

import os
import re
from collections.abc import Callable, Mapping
from urllib.parse import urlsplit

from core.config import (
    ConfigError,
    _is_shared_redis,
    admin_allowed_networks,
    app_env,
    assert_cors_regex_safe,
    assert_frontend_url_safe,
    assert_payment_provider_safe,
    assert_pii_key_safe,
    cors_origin_regex,
    flutterwave_env_conflict,
    is_production,
)
from core.logging import configure as configure_logging
from core.logging import get_logger
from shared.notify import assert_notifier_safe

log = get_logger("paintacles.boot")

MIN_SECRET_CHARS = 32
_PLACEHOLDER = re.compile(
    r"^(change[-_ ]?me|replace[-_ ]?me|todo|secret|password|example)", re.IGNORECASE
)
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})
_R2_VARS = ("R2_ENDPOINT", "R2_BUCKET", "R2_ACCESS_KEY", "R2_SECRET_KEY", "R2_PUBLIC_BASE")

_ran = False


def _get(env: Mapping[str, str], name: str) -> str:
    """Fetch and strip a string configuration value from environment mapping.

    :param env: Source environment mapping.
    :param name: Variable key to retrieve.
    :return: Stripped string value or empty string.
    """
    return (env.get(name) or "").strip()


def _secret_problem(env: Mapping[str, str], name: str) -> str | None:
    """A secret must be set, long enough, and not the .env.example placeholder.

    :param env: Source environment mapping.
    :param name: Secret environment variable name.
    :return: Problem description string if invalid, or None if valid.
    """
    value = _get(env, name)
    if not value:
        return f"{name} is not set"
    if _PLACEHOLDER.match(value):
        return f"{name} is still the placeholder from .env.example"
    if len(value.encode()) < MIN_SECRET_CHARS:
        return f"{name} must be at least {MIN_SECRET_CHARS} characters"
    return None


def _guard(check: Callable[[Mapping[str, str]], None], env: Mapping[str, str]) -> list[str]:
    """Run an existing fail-closed assertion and report its failure as a problem.

    :param check: Guard function accepting environment mapping.
    :param env: Source environment mapping.
    :return: List of error messages captured from ConfigError.
    """
    try:
        check(env)
    except ConfigError as exc:
        return [str(exc)]
    return []


def problems(env: Mapping[str, str]) -> list[str]:
    """Everything that must be right in production. Outside it these are warnings.

    :param env: Source environment mapping to validate.
    :return: List of fatal production configuration problem descriptions.
    """
    out: list[str] = []

    if msg := _secret_problem(env, "SECRET_KEY"):
        out.append(msg)
    database = _get(env, "DATABASE_URL")
    if not database:
        out.append("DATABASE_URL is not set (the localhost default is for development)")
    elif (urlsplit(database).hostname or "") in _LOOPBACK:
        out.append("DATABASE_URL points at localhost")

    # Inbound webhooks. Flutterwave's secret is checked with the rest of its settings below.
    if not _get(env, "PRINTIFY_WEBHOOK_SECRET"):
        out.append("PRINTIFY_WEBHOOK_SECRET is not set: Printify webhooks would be unauthenticated")

    # Printful signs nothing: once it is in use its endpoint needs the secret in its URL.
    if _get(env, "PRINTFUL_API_TOKEN") and not _get(env, "PRINTFUL_WEBHOOK_SECRET"):
        out.append("PRINTFUL_WEBHOOK_SECRET is not set: Printful webhooks would be unauthenticated")
    for value in filter(None, (v.strip() for v in _get(env, "PRINTFUL_WEBHOOK_SECRET").split(","))):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            out.append("PRINTFUL_WEBHOOK_SECRET must be URL safe (letters, digits, - and _)")
        elif len(value) < MIN_SECRET_CHARS:
            out.append(f"PRINTFUL_WEBHOOK_SECRET must be at least {MIN_SECRET_CHARS} characters")

    # Fulfillment provider and object storage.
    for name in ("PRINTIFY_API_TOKEN", "PRINTIFY_SHOP_ID", *_R2_VARS):
        if not _get(env, name):
            out.append(f"{name} is not set")
    for name in ("R2_ENDPOINT", "R2_PUBLIC_BASE"):
        if _get(env, name) and not _get(env, name).startswith("https://"):
            out.append(f"{name} must use https")

    # Promotional email must carry the sender's postal address.
    if _get(env, "NOTIFY_PROVIDER").lower() == "brevo" and not _get(env, "COMPANY_POSTAL_ADDRESS"):
        out.append(
            "COMPANY_POSTAL_ADDRESS is not set: promotional email must carry a postal address"
        )

    # Background work (emails, payment reconcile, order release) needs some way to run:
    # a worker on a real Redis, or the pull routes behind TASK_PULL_SECRET (or both).
    broker = _get(env, "TASK_BROKER_URL")
    pull_set = bool(_get(env, "TASK_PULL_SECRET"))
    if pull_set and (msg := _secret_problem(env, "TASK_PULL_SECRET")):
        out.append(msg)
    if not (broker and _is_shared_redis(broker)) and not pull_set:
        out.append(
            "no way to run background tasks: set TASK_BROKER_URL to a real Redis (worker mode) "
            "or TASK_PULL_SECRET (route mode)"
        )

    if "*" in [origin.strip() for origin in _get(env, "CORS_ORIGINS").split(",")]:
        out.append("CORS_ORIGINS must list origins, not '*'")

    # Settings that already carry their own guard (each also runs lazily at first use). The
    # payment guard covers Flutterwave's credentials and, in production, a sandbox mode.
    try:
        _ = admin_allowed_networks(env)
    except ValueError as exc:
        out.append(f"ADMIN_ALLOWED_IPS is not a list of IPs or CIDR ranges: {exc}")
    for check in (
        assert_payment_provider_safe,
        assert_pii_key_safe,
        assert_frontend_url_safe,
        assert_cors_regex_safe,
        assert_notifier_safe,
    ):
        out += _guard(check, env)
    return out


def advisories(env: Mapping[str, str]) -> list[str]:
    """Worth knowing, never fatal, reported in every environment.

    :param env: Source environment mapping to inspect.
    :return: List of non-fatal advisory strings.
    """
    out: list[str] = []
    if not _get(env, "SENTRY_DSN"):
        out.append("SENTRY_DSN is not set: exceptions are not reported")
    if not _get(env, "CORS_ORIGINS"):
        out.append("CORS_ORIGINS is empty: no browser origin may call the API")
    if not _get(env, "IMAGE_HOST_ALLOWLIST"):
        out.append("IMAGE_HOST_ALLOWLIST is empty: product images cannot be added or resized")
    if env.get("ARTWORK_HOST_ALLOWLIST") is not None and not _get(env, "ARTWORK_HOST_ALLOWLIST"):
        out.append("ARTWORK_HOST_ALLOWLIST is empty: Printify design files cannot be fetched")
    if not _get(env, "TRUSTED_PROXY_HEADER"):
        out.append(
            "TRUSTED_PROXY_HEADER is not set: rate limits key on the socket address, which "
            "behind a proxy is the proxy itself, and the per-address card limit is switched off"
        )
    if is_production(env) and not _get(env, "ADMIN_ALLOWED_IPS"):
        out.append(
            "ADMIN_ALLOWED_IPS is not set: the admin API accepts any network, and an admin "
            "without the authenticator switched on is protected by their password alone"
        )
    if is_production(env) and _get(env, "FLUTTERWAVE_SANDBOX_SCENARIO_KEY"):
        out.append("FLUTTERWAVE_SANDBOX_SCENARIO_KEY is set and ignored in production")
    if is_production(env):
        try:
            pattern = cors_origin_regex(env)
        except ConfigError:
            pattern = None  # a bad pattern is already a refusal above
        if pattern:
            out.append(
                f"CORS_ALLOW_REGEX is on in production: any origin matching {pattern} may call "
                "the API, so frontend previews reach live data"
            )
    return out


def _flutterwave_conflict(env: Mapping[str, str]) -> str | None:
    """ENV and FLUTTERWAVE_ENV disagree, for an app that actually uses Flutterwave. In
    production the load guard already refuses the sandbox direction; this adds the other one
    (production credentials on a non-production app) as a warning.

    :param env: Source environment mapping.
    :return: Conflict description string if settings disagree, or None.
    """
    if (env.get("PAYMENT_PROVIDER") or "test").strip().lower() != "flutterwave":
        return None
    try:
        return flutterwave_env_conflict(env)
    except ConfigError:
        return None  # an unreadable FLUTTERWAVE_ENV is already reported by the payment guard


def run_boot_checks(environ: Mapping[str, str] | None = None) -> list[str]:
    """Validate the environment. Returns the warnings; raises ConfigError in production.

    :param environ: Optional environment mapping; defaults to os.environ if omitted.
    :return: List of warning advisory messages.
    """
    global _ran
    if environ is None:
        if _ran:
            return []
        _ran = True
        # Whichever entrypoint gets here first (the API imports the worker module while it
        # loads its routers), the warnings below leave as JSON like every other log line.
        configure_logging(os.getenv("LOG_LEVEL", "INFO"))
    env: Mapping[str, str] = os.environ if environ is None else environ
    found = list(dict.fromkeys(problems(env)))
    if is_production(env):
        if found:
            raise ConfigError("refusing to start in production: " + "; ".join(found))
        warnings = advisories(env)
    else:
        conflict = _flutterwave_conflict(env)
        warnings = found + ([conflict] if conflict else []) + advisories(env)
    for message in warnings:
        log.warning("boot check (%s): %s", app_env(env), message)
    return warnings
