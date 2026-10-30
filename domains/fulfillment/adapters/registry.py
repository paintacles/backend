"""Adapter registry. Core resolves providers by name; construction reads
env creds in exactly one place. Unknown names fail fast.
"""

import os
from typing import Literal, overload

from domains.fulfillment.adapters.printful import PrintfulAdapter
from domains.fulfillment.adapters.printify import PrintifyAdapter
from domains.fulfillment.adapters.test_adapter import TestAdapter
from shared.providers import ProviderAdapter

_CACHE: dict[tuple, ProviderAdapter] = {}


@overload
def get(name: Literal["printify"]) -> PrintifyAdapter: ...


@overload
def get(name: Literal["printful"]) -> PrintfulAdapter: ...


@overload
def get(name: Literal["test"]) -> TestAdapter: ...


@overload
def get(name: str) -> ProviderAdapter: ...


def get(name: str) -> ProviderAdapter:
    """Adapters that hold an HTTP client are built once per credential set and reused:
    shipping quotes run on the buyer's request path, so a client per call would leak sockets.

    :param name: Provider name identifier ('printify', 'printful', 'test').
    :return: Resolved ProviderAdapter instance.
    """
    if name == "test":
        return TestAdapter()
    key = (name, os.getenv("PRINTIFY_API_TOKEN", ""), os.getenv("PRINTIFY_SHOP_ID", ""))
    if key not in _CACHE:
        _CACHE[key] = _build(name)
    return _CACHE[key]


def reset() -> None:
    """Clear cached provider adapter instances."""
    _CACHE.clear()


def _build(name: str) -> ProviderAdapter:
    """Construct a fresh provider adapter instance based on provider name.

    :param name: Provider name ('printful', 'printify', 'test').
    :return: Newly instantiated ProviderAdapter.
    """
    if name == "printful":
        token = os.getenv("PRINTFUL_API_TOKEN", "")
        if not token:
            raise RuntimeError("PRINTFUL_API_TOKEN is not set")
        return PrintfulAdapter(token, store_id=os.getenv("PRINTFUL_STORE_ID") or None)
    if name == "printify":
        token = os.getenv("PRINTIFY_API_TOKEN", "")
        shop_id = os.getenv("PRINTIFY_SHOP_ID", "")
        if not token or not shop_id:
            raise RuntimeError("PRINTIFY_API_TOKEN / PRINTIFY_SHOP_ID must both be set")
        return PrintifyAdapter(token, shop_id)
    if name == "test":
        return TestAdapter()
    raise ValueError(f"unknown provider: {name}")
