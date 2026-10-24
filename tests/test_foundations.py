"""Config parsing, field encryption, phone and country rules."""

import base64
import os

import pytest

from core import config, crypto
from core.config import ConfigError
from shared import geo
from shared.phone import normalize_phone


def _key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


# -- config -------------------------------------------------------------------------------


@pytest.mark.parametrize(("raw", "expected"), [(None, 60), ("0", 0), ("90", 90), ("1440", 1440)])
def test_hold_minutes(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("ORDER_HOLD_MINUTES", raising=False)
    else:
        monkeypatch.setenv("ORDER_HOLD_MINUTES", raw)
    assert config.order_hold_minutes() == expected


@pytest.mark.parametrize("raw", ["-1", "1441", "abc", "1.5"])
def test_hold_minutes_rejects_bad_values(monkeypatch, raw):
    monkeypatch.setenv("ORDER_HOLD_MINUTES", raw)
    with pytest.raises(ConfigError):
        config.order_hold_minutes()


def test_shipping_markup_defaults_to_twenty_and_validates(monkeypatch):
    monkeypatch.delenv("SHIPPING_MARKUP_PERCENT", raising=False)
    assert str(config.shipping_markup_percent()) == "20"
    monkeypatch.setenv("SHIPPING_MARKUP_PERCENT", "12.5")
    assert str(config.shipping_markup_percent()) == "12.5"
    for bad in ("-1", "100.5", "abc", "nan"):
        monkeypatch.setenv("SHIPPING_MARKUP_PERCENT", bad)
        with pytest.raises(ConfigError):
            config.shipping_markup_percent()


def test_other_settings_have_safe_defaults(monkeypatch):
    for name in (
        "FX_MAX_AGE_HOURS",
        "SHIPPING_MAX_AGE_HOURS",
        "SHIPPING_QUOTE_TIMEOUT_SECONDS",
        "SHIPPING_QUOTE_CACHE_SECONDS",
        "FREE_SHIPPING_AT_USD_MINOR",
    ):
        monkeypatch.delenv(name, raising=False)
    assert config.fx_max_age_hours() == 72
    assert config.shipping_max_age_hours() == 72
    assert str(config.shipping_quote_timeout_seconds()) == "3"
    assert config.shipping_quote_cache_seconds() == 300
    assert config.free_shipping_at_usd_minor() == 0  # free shipping is never the default


def test_pii_keys_required_outside_local_and_test():
    with pytest.raises(ConfigError):
        config.assert_pii_key_safe({"ENV": "production"})
    config.assert_pii_key_safe({"ENV": "local"})
    config.assert_pii_key_safe({"ENV": "production", "PII_ENCRYPTION_KEYS": f"k1:{_key()}"})


@pytest.mark.parametrize(
    "raw",
    [
        "nocolon",
        "k1:not-base64!",
        f"k1:{base64.b64encode(b'short').decode()}",
        f"k1:{_key()},k1:{_key()}",
    ],
)
def test_pii_keys_reject_malformed(raw):
    with pytest.raises(ConfigError):
        config.pii_encryption_keys({"ENV": "production", "PII_ENCRYPTION_KEYS": raw})


# -- encryption ----------------------------------------------------------------------------


def test_encrypt_round_trip_and_nondeterministic():
    a = crypto.encrypt_field("+14155550100", "customer.phone")
    b = crypto.encrypt_field("+14155550100", "customer.phone")
    assert a != b and a.startswith("v1:") and "4155550100" not in a
    assert crypto.decrypt_field(a, "customer.phone") == "+14155550100"


def test_ciphertext_does_not_decrypt_under_another_label():
    token = crypto.encrypt_field("+14155550100", "customer.phone")
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_field(token, "address.phone")


def test_tampered_or_plain_values_are_refused():
    token = crypto.encrypt_field("x", "l")
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_field(token[:-4] + "AAAA", "l")
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_field("+14155550100", "l")


def test_key_rotation_keeps_old_ciphertext_readable(monkeypatch):
    k1, k2 = _key(), _key()
    monkeypatch.setenv("PII_ENCRYPTION_KEYS", f"k1:{k1}")
    old = crypto.encrypt_field("secret", "l")
    monkeypatch.setenv("PII_ENCRYPTION_KEYS", f"k2:{k2},k1:{k1}")
    new = crypto.encrypt_field("secret", "l")
    assert old.startswith("v1:k1:") and new.startswith("v1:k2:")
    assert crypto.decrypt_field(old, "l") == crypto.decrypt_field(new, "l") == "secret"
    monkeypatch.setenv("PII_ENCRYPTION_KEYS", f"k2:{k2}")
    with pytest.raises(crypto.DecryptionError):
        crypto.decrypt_field(old, "l")


async def test_phone_columns_hold_ciphertext(db):
    from sqlalchemy import text

    from domains.customers.models import Customer

    c = Customer(email="enc@example.com", password_hash="x", phone="+14155550100")
    db.add(c)
    await db.flush()
    raw = (
        await db.execute(text("SELECT phone FROM customers WHERE email = 'enc@example.com'"))
    ).scalar()
    assert raw.startswith("v1:") and "4155550100" not in raw
    await db.refresh(c)
    assert c.phone == "+14155550100"


# -- phone ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("+1 (415) 555-0100", "+14155550100"),
        ("+234 803 123 4567", "+2348031234567"),
        ("+44 7911 123456", "+447911123456"),
        ("+49 151 23456789", "+4915123456789"),
        ("  +1.415.555.0100  ", "+14155550100"),
    ],
)
def test_phone_accepts_and_canonicalizes(raw, canonical):
    assert normalize_phone(raw) == canonical


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "0123456789",
        "+1234567",
        "+1234567890123456",
        "+abc",
        "415-555-0100",
        "+0123456789",
        # Right length, but not a number any country's plan has.
        "+12345678",
        "+123456789012345",
        "+999 1234 5678",
        "+1 123 456 7890",
        # Letters and extensions are not part of a number we dial.
        "+1 800 FLOWERS",
        "+1 415 555 0100 ext. 12",
        # Too many digits, whatever the country.
        "+234 803 123 4567 8901",
        # No country code: nothing to read it against.
        "07911 123456",
    ],
)
def test_phone_rejects(raw):
    with pytest.raises(ValueError, match="invalid_phone"):
        normalize_phone(raw)


# -- countries -----------------------------------------------------------------------------


def test_country_normalization_and_blocked_codes():
    assert geo.normalize_country(" gb ") == "GB"
    for bad in ("ZZ", "USA", "U1", "", "RU", "CU", "UA", "EC", "XK"):
        with pytest.raises(ValueError, match="unsupported_country"):
            geo.normalize_country(bad)


def test_every_shippable_country_has_a_usable_rule():
    assert len(geo.shippable_countries()) > 200
    for country in geo.shippable_countries():
        if country.postal_example:
            assert geo.validate_postal(country.code, country.postal_example)


@pytest.mark.parametrize(
    ("country", "postal", "ok"),
    [
        ("US", "90210", True),
        ("US", "90210-1234", True),
        ("US", "9021", False),
        ("GB", "SW1A 1AA", True),
        ("NG", "100001", True),
        ("NG", "1000", False),
        ("CA", "K1A 0B1", True),
        ("GH", "", True),  # no postal codes in use
        ("DE", "", False),
    ],
)
def test_postal_rules(country, postal, ok):
    if ok:
        geo.validate_postal(country, postal)
    else:
        with pytest.raises(ValueError, match="invalid_postal_code"):
            geo.validate_postal(country, postal)


def test_province_rules():
    assert geo.validate_province("US", "ca") == "CA"
    with pytest.raises(ValueError, match="province_required"):
        geo.validate_province("US", "")
    with pytest.raises(ValueError, match="invalid_province"):
        geo.validate_province("US", "ZZ")
    assert geo.validate_province("GB", None) is None
