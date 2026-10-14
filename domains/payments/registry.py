"""PSP selection. `PAYMENT_PROVIDER=test|flutterwave` (default test).

Resolved lazily and cached per process. Misconfiguration raises ConfigError
(a RuntimeError), so a half-configured Flutterwave can never silently fall
back to the approve-everything TestProvider: the app refuses to boot
(core.config.assert_payment_provider_safe) and any late resolution fails
closed with the same error.
"""

import os

from core.config import ConfigError, assert_payment_provider_safe, load_flutterwave_settings
from domains.payments.providers import PaymentProvider, TestProvider

_cached: PaymentProvider | None = None


def get_provider() -> PaymentProvider:
    global _cached
    if _cached is not None:
        return _cached
    assert_payment_provider_safe()
    name = (os.getenv("PAYMENT_PROVIDER") or "test").lower()
    if name == "test":
        _cached = TestProvider()
    elif name == "flutterwave":
        _cached = _build_flutterwave()
    else:  # unreachable after the guard; kept for exhaustiveness
        raise ConfigError("PAYMENT_PROVIDER must be 'test' or 'flutterwave'")
    return _cached


def set_provider(provider: PaymentProvider | None) -> None:
    """Install (or clear with None) the process-wide provider. Tests and ops tooling."""
    global _cached
    _cached = provider


def _build_flutterwave() -> PaymentProvider:
    # Imported here so the TestProvider path never loads the adapter or crypto deps.
    from domains.payments.flutterwave.auth import FlutterwaveTokenManager
    from domains.payments.flutterwave.client import FlutterwaveClient
    from domains.payments.flutterwave.crypto import AESEncryptor
    from domains.payments.flutterwave.provider import FlutterwaveProvider

    settings = load_flutterwave_settings()
    tokens = FlutterwaveTokenManager(settings)
    client = FlutterwaveClient(settings, tokens)
    return FlutterwaveProvider(settings, client, AESEncryptor(settings.encryption_keys[0]))
