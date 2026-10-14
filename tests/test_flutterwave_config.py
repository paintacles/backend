"""Flutterwave settings loader and startup guard: fail closed, name variables only."""

import base64

import pytest

from core.config import ConfigError, assert_payment_provider_safe, load_flutterwave_settings

KEY = base64.b64encode(b"k" * 32).decode()
SANDBOX = {
    "ENV": "local",
    "FLUTTERWAVE_ENV": "sandbox",
    "FLUTTERWAVE_REDIRECT_URL": "https://shop.example.com/pay/return",
    "FLUTTERWAVE_SANDBOX_CLIENT_ID": "cid",
    "FLUTTERWAVE_SANDBOX_CLIENT_SECRET": "s3cret-value",
    "FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS": KEY,
    "FLUTTERWAVE_SANDBOX_WEBHOOK_SECRET": "whsec",
}


def test_sandbox_loads_and_repr_hides_secrets():
    s = load_flutterwave_settings(SANDBOX)
    assert s.env == "sandbox" and s.base_url == "https://developersandbox-api.flutterwave.com"
    assert s.encryption_keys == (KEY,)
    assert "s3cret-value" not in repr(s) and "whsec" not in repr(s) and KEY not in repr(s)


def test_missing_values_are_named_not_leaked():
    env = {k: v for k, v in SANDBOX.items() if k != "FLUTTERWAVE_SANDBOX_CLIENT_SECRET"}
    with pytest.raises(ConfigError) as exc:
        load_flutterwave_settings(env)
    assert "FLUTTERWAVE_SANDBOX_CLIENT_SECRET" in str(exc.value)
    assert "s3cret" not in str(exc.value)


def test_sandbox_refused_in_production_and_production_refused_elsewhere():
    with pytest.raises(ConfigError):
        load_flutterwave_settings({**SANDBOX, "ENV": "production"})
    with pytest.raises(ConfigError):
        load_flutterwave_settings({**SANDBOX, "FLUTTERWAVE_ENV": "production"})


def test_production_loads_only_with_production_env_and_ignores_scenario_key():
    prod = {
        "ENV": "production",
        "FLUTTERWAVE_ENV": "production",
        "FLUTTERWAVE_REDIRECT_URL": "https://shop.example.com/pay/return",
        "FLUTTERWAVE_PRODUCTION_CLIENT_ID": "cid",
        "FLUTTERWAVE_PRODUCTION_CLIENT_SECRET": "sec",
        "FLUTTERWAVE_PRODUCTION_ENCRYPTION_KEYS": KEY,
        "FLUTTERWAVE_PRODUCTION_WEBHOOK_SECRET": "wh",
        "FLUTTERWAVE_SANDBOX_SCENARIO_KEY": "scenario:auth_3ds&issuer:approved",
    }
    s = load_flutterwave_settings(prod)
    assert s.base_url == "https://api.flutterwave.com" and s.scenario_key is None


@pytest.mark.parametrize(
    ("patch", "needle"),
    [
        ({"FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS": "not base64!!"}, "base64"),
        ({"FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS": base64.b64encode(b"short").decode()}, "AES"),
        ({"FLUTTERWAVE_REDIRECT_URL": "http://evil.example.com/x"}, "https"),
        ({"FLUTTERWAVE_ENV": "staging"}, "FLUTTERWAVE_ENV"),
    ],
)
def test_invalid_values_rejected(patch, needle):
    with pytest.raises(ConfigError, match=needle):
        load_flutterwave_settings({**SANDBOX, **patch})


def test_multiple_keys_first_wins():
    other = base64.b64encode(b"z" * 16).decode()
    s = load_flutterwave_settings(
        {**SANDBOX, "FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS": f"{KEY}, {other}"}
    )
    assert s.encryption_keys == (KEY, other)


def test_startup_guard_blocks_test_provider_in_production():
    with pytest.raises(ConfigError):
        assert_payment_provider_safe({"ENV": "production", "PAYMENT_PROVIDER": "test"})
    with pytest.raises(ConfigError):
        assert_payment_provider_safe({"ENV": "production"})  # default is test
    assert_payment_provider_safe({"ENV": "local"})  # dev default is fine
    with pytest.raises(ConfigError):
        assert_payment_provider_safe({"ENV": "local", "PAYMENT_PROVIDER": "flutterwave"})
    assert_payment_provider_safe({**SANDBOX, "PAYMENT_PROVIDER": "flutterwave"})
    with pytest.raises(ConfigError):
        assert_payment_provider_safe({"ENV": "local", "PAYMENT_PROVIDER": "stripe"})
