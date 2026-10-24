"""Boot checks: production refuses to start misconfigured, other environments only warn."""

import base64
import logging

import pytest

from core import boot
from core.boot import run_boot_checks
from core.config import (
    ConfigError,
    app_env,
    flutterwave_env_conflict,
    is_production,
    load_flutterwave_settings,
)

KEY = base64.b64encode(b"k" * 32).decode()
PII = base64.b64encode(b"p" * 32).decode()

PRODUCTION = {
    "ENV": "production",
    "SECRET_KEY": "s" * 48,
    "DATABASE_URL": "postgresql://user:pw@db.example.com/paintacles",
    "FRONTEND_BASE_URL": "https://shop.example.com",
    "PII_ENCRYPTION_KEYS": f"k1:{PII}",
    "PRINTIFY_API_TOKEN": "tok",
    "PRINTIFY_SHOP_ID": "123",
    "PRINTIFY_WEBHOOK_SECRET": "w" * 40,
    "R2_ENDPOINT": "https://acct.r2.cloudflarestorage.com",
    "R2_BUCKET": "bucket",
    "R2_ACCESS_KEY": "ak",
    "R2_SECRET_KEY": "sk",
    "R2_PUBLIC_BASE": "https://cdn.example.com",
    "TASK_BROKER_URL": "rediss://default:pw@redis.example.com:6379",
    "NOTIFY_PROVIDER": "brevo",
    "BREVO_API_KEY": "bk",
    "BREVO_SENDER_EMAIL": "hi@example.com",
    "COMPANY_POSTAL_ADDRESS": "1 Harbour Road, Accra, Ghana",
    "PAYMENT_PROVIDER": "flutterwave",
    "FLUTTERWAVE_ENV": "production",
    "FLUTTERWAVE_PRODUCTION_CLIENT_ID": "cid",
    "FLUTTERWAVE_PRODUCTION_CLIENT_SECRET": "sec",
    "FLUTTERWAVE_PRODUCTION_ENCRYPTION_KEYS": KEY,
    "FLUTTERWAVE_PRODUCTION_WEBHOOK_SECRET": "wh",
}


def refusal(env: dict) -> str:
    with pytest.raises(ConfigError) as exc:
        run_boot_checks(env)
    return str(exc.value)


def test_a_complete_production_environment_boots():
    run_boot_checks(PRODUCTION)


@pytest.mark.parametrize(
    "name",
    [
        "SECRET_KEY",
        "DATABASE_URL",
        "COMPANY_POSTAL_ADDRESS",
        "PRINTIFY_WEBHOOK_SECRET",
        "PRINTIFY_API_TOKEN",
        "PRINTIFY_SHOP_ID",
        "R2_ENDPOINT",
        "R2_BUCKET",
        "R2_ACCESS_KEY",
        "R2_SECRET_KEY",
        "R2_PUBLIC_BASE",
        "PII_ENCRYPTION_KEYS",
        "FRONTEND_BASE_URL",
        "BREVO_API_KEY",
        "FLUTTERWAVE_PRODUCTION_WEBHOOK_SECRET",
    ],
)
def test_production_refuses_a_missing_critical_variable_and_names_it(name):
    env = {k: v for k, v in PRODUCTION.items() if k != name}
    assert name in refusal(env)


def test_production_lists_every_problem_at_once():
    message = refusal({"ENV": "production"})
    for name in ("SECRET_KEY", "PRINTIFY_WEBHOOK_SECRET", "R2_BUCKET", "PAYMENT_PROVIDER"):
        assert name in message


def test_the_printify_webhook_secret_alone_blocks_production():
    env = {**PRODUCTION, "PRINTIFY_WEBHOOK_SECRET": "  "}
    assert "PRINTIFY_WEBHOOK_SECRET" in refusal(env)


@pytest.mark.parametrize("name", ["SECRET_KEY", "TASK_PULL_SECRET"])
def test_placeholder_and_short_secrets_are_refused_in_production(name):
    assert "placeholder" in refusal({**PRODUCTION, name: "change-me-to-a-long-random-value"})
    assert "at least" in refusal({**PRODUCTION, name: "short-but-real"})


def test_production_needs_some_way_to_run_background_tasks():
    env = {**PRODUCTION, "TASK_BROKER_URL": "redis://localhost:6379/0"}
    assert "background tasks" in refusal(env)
    run_boot_checks({**env, "TASK_PULL_SECRET": "p" * 40})  # route mode alone is enough


def test_production_refuses_localhost_database_and_wildcard_cors():
    assert "localhost" in refusal({**PRODUCTION, "DATABASE_URL": "postgresql://u@localhost/db"})
    assert "CORS_ORIGINS" in refusal({**PRODUCTION, "CORS_ORIGINS": "https://a.example,*"})


def test_secret_values_never_appear_in_the_refusal():
    message = refusal({**PRODUCTION, "SECRET_KEY": "change-me-to-a-long-random-value"})
    assert "change-me-to-a-long-random-value" not in message


def test_outside_production_the_same_problems_only_warn(caplog):
    caplog.set_level(logging.WARNING, logger="paintacles.boot")
    warnings = run_boot_checks({"ENV": "local"})
    joined = " ".join(warnings)
    for name in ("SECRET_KEY", "PRINTIFY_WEBHOOK_SECRET", "R2_BUCKET"):
        assert name in joined
    assert "PRINTIFY_WEBHOOK_SECRET" in caplog.text


# -- ENV spellings ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("production", "production"),
        ("PROD", "production"),
        (" Production ", "production"),
        ("dev", "local"),
        ("development", "local"),
        ("local", "local"),
        ("staging", "staging"),
        ("test", "test"),
    ],
)
def test_env_spellings_are_normalised(raw, canonical):
    assert app_env({"ENV": raw}) == canonical
    assert is_production({"ENV": raw}) is (canonical == "production")


def test_unset_env_is_local_and_an_unknown_env_is_refused():
    assert app_env({}) == "local"
    with pytest.raises(ConfigError, match="ENV"):
        app_env({"ENV": "prodution"})  # a typo must not switch every production guard off
    with pytest.raises(ConfigError, match="ENV"):
        run_boot_checks({"ENV": "prodution"})


def test_prod_alias_gets_production_guards():
    env = {**PRODUCTION, "ENV": "prod", "PRINTIFY_WEBHOOK_SECRET": ""}
    assert "PRINTIFY_WEBHOOK_SECRET" in refusal(env)


# -- Flutterwave pairing -----------------------------------------------------------------

SANDBOX = {
    "ENV": "local",
    "PAYMENT_PROVIDER": "flutterwave",
    "FLUTTERWAVE_ENV": "sandbox",
    "FLUTTERWAVE_SANDBOX_CLIENT_ID": "cid",
    "FLUTTERWAVE_SANDBOX_CLIENT_SECRET": "sec",
    "FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS": KEY,
    "FLUTTERWAVE_SANDBOX_WEBHOOK_SECRET": "wh",
}


@pytest.mark.parametrize(
    ("env", "fw", "conflict"),
    [
        ("production", "production", False),
        ("prod", "production", False),
        ("prod", "prod", False),
        ("local", "sandbox", False),
        ("dev", "sandbox", False),
        ("dev", "dev", False),
        ("staging", "sandbox", False),
        ("production", "sandbox", True),
        ("prod", "dev", True),
        ("local", "production", True),
        ("dev", "prod", True),
        ("staging", "production", True),
    ],
)
def test_flutterwave_env_must_pair_with_env(env, fw, conflict):
    result = flutterwave_env_conflict({"ENV": env, "FLUTTERWAVE_ENV": fw})
    assert (result is not None) is conflict


def test_sandbox_on_a_production_app_blocks_the_boot():
    env = {
        **PRODUCTION,
        "FLUTTERWAVE_ENV": "sandbox",
        "FLUTTERWAVE_SANDBOX_CLIENT_ID": "cid",
        "FLUTTERWAVE_SANDBOX_CLIENT_SECRET": "sec",
        "FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS": KEY,
        "FLUTTERWAVE_SANDBOX_WEBHOOK_SECRET": "wh",
    }
    assert "FLUTTERWAVE_ENV=sandbox" in refusal(env)
    env["FLUTTERWAVE_ENV"] = "dev"  # the alias is the same sandbox
    assert "FLUTTERWAVE_ENV=sandbox" in refusal(env)


def test_production_credentials_on_a_dev_box_warn_but_boot(caplog):
    caplog.set_level(logging.WARNING, logger="paintacles.boot")
    env = {
        **SANDBOX,
        "FLUTTERWAVE_ENV": "production",
        "FLUTTERWAVE_PRODUCTION_CLIENT_ID": "cid",
        "FLUTTERWAVE_PRODUCTION_CLIENT_SECRET": "sec",
        "FLUTTERWAVE_PRODUCTION_ENCRYPTION_KEYS": KEY,
        "FLUTTERWAVE_PRODUCTION_WEBHOOK_SECRET": "wh",
    }
    warnings = run_boot_checks(env)
    assert any("move real money" in w for w in warnings)
    assert "move real money" in caplog.text
    assert load_flutterwave_settings(env).env == "production"


def test_a_matching_dev_pair_has_no_flutterwave_warning():
    assert not any("FLUTTERWAVE_ENV" in w for w in run_boot_checks(SANDBOX))


def test_an_invalid_flutterwave_env_is_still_refused():
    with pytest.raises(ConfigError, match="FLUTTERWAVE_ENV"):
        load_flutterwave_settings({**SANDBOX, "FLUTTERWAVE_ENV": "staging"})


# -- the process-wide run ------------------------------------------------------------------


def test_the_process_wide_check_runs_once(monkeypatch, caplog):
    monkeypatch.setattr(boot, "_ran", False)
    monkeypatch.setenv("ENV", "local")
    caplog.set_level(logging.WARNING, logger="paintacles.boot")
    assert run_boot_checks()
    assert run_boot_checks() == []  # a second entrypoint in the same process stays quiet


def test_admin_network_allowlist_must_parse_and_is_advised_in_production():
    assert "ADMIN_ALLOWED_IPS" in refusal({**PRODUCTION, "ADMIN_ALLOWED_IPS": "not-an-ip"})
    run_boot_checks({**PRODUCTION, "ADMIN_ALLOWED_IPS": "203.0.113.0/24"})
    assert any("ADMIN_ALLOWED_IPS" in w for w in run_boot_checks(PRODUCTION))


def test_printful_in_use_needs_its_webhook_secret_in_production():
    env = {**PRODUCTION, "PRINTFUL_API_TOKEN": "tok"}
    assert "PRINTFUL_WEBHOOK_SECRET" in refusal(env)
    run_boot_checks({**env, "PRINTFUL_WEBHOOK_SECRET": "p" * 40})
    run_boot_checks(PRODUCTION)  # Printful unused: nothing to protect
    run_boot_checks({**env, "PRINTFUL_WEBHOOK_SECRET": f"{'a' * 40},{'b' * 40}"})  # rotation


def test_the_printful_secret_must_be_url_safe_and_long_enough_for_production():
    env = {**PRODUCTION, "PRINTFUL_API_TOKEN": "tok"}
    assert "URL safe" in refusal({**env, "PRINTFUL_WEBHOOK_SECRET": "a/b?" + "c" * 40})
    assert "at least" in refusal({**env, "PRINTFUL_WEBHOOK_SECRET": "short"})


def test_an_emptied_design_file_allowlist_is_advised_but_unset_is_fine():
    assert any(
        "ARTWORK_HOST_ALLOWLIST" in w
        for w in run_boot_checks({**PRODUCTION, "ARTWORK_HOST_ALLOWLIST": ""})
    )
    assert not any("ARTWORK_HOST_ALLOWLIST" in w for w in run_boot_checks(PRODUCTION))


def test_a_tight_preview_origin_pattern_boots_in_production_with_a_warning():
    env = {
        **PRODUCTION,
        "CORS_ALLOW_REGEX": "true",
        "CORS_ORIGIN_REGEX": r"https://[a-z0-9-]+\.shop\.example",
    }
    warnings = run_boot_checks(env)
    assert any("CORS_ALLOW_REGEX is on in production" in w for w in warnings)
    assert not any(
        "CORS_ALLOW_REGEX" in w for w in run_boot_checks({**env, "CORS_ALLOW_REGEX": "false"})
    )


def test_a_loose_preview_origin_pattern_blocks_a_production_boot():
    for pattern in (r"https://[a-z0-9-]+\.pages\.dev", ".*", r"http://[a-z0-9-]+\.shop\.example"):
        env = {**PRODUCTION, "CORS_ALLOW_REGEX": "true", "CORS_ORIGIN_REGEX": pattern}
        assert "CORS_ORIGIN_REGEX" in refusal(env)
    assert "CORS_ORIGIN_REGEX is required" in refusal({**PRODUCTION, "CORS_ALLOW_REGEX": "true"})
