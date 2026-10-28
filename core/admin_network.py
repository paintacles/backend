"""Optional network allowlist for the admin API (`ADMIN_ALLOWED_IPS`, addresses or CIDR ranges).
Unset means open. It is a second lock behind the password and authenticator, so a stolen
credential is useless from outside the office or VPN."""

import ipaddress

from fastapi import Request, status

from core.config import ConfigError, admin_allowed_networks
from core.errors import AppError
from core.rate_limit import client_ip


def assert_admin_networks_valid() -> None:
    """Startup guard: a typo here must stop the boot, not silently open (or lock) the console."""
    try:
        _ = admin_allowed_networks()
    except ValueError as exc:
        raise ConfigError(f"ADMIN_ALLOWED_IPS is not a list of IPs or CIDR ranges: {exc}") from exc


def admin_network_guard(request: Request) -> None:
    """FastAPI dependency enforcing that the caller IP is within ADMIN_ALLOWED_IPS if set.

    :param request: The incoming HTTP request to inspect for client IP.
    :return: None.
    """
    networks = admin_allowed_networks()
    if not networks:
        return
    try:
        caller = ipaddress.ip_address(client_ip(request))
    except ValueError:
        caller = None
    if caller is None or not any(caller in network for network in networks):
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "network_not_allowed",
            "The admin console is not available from this network",
        )
