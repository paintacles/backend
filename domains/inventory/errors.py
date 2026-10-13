"""Inventory domain errors."""

from domains.inventory.models import Provider


class UnknownProviderError(Exception):
    def __init__(self, provider: str) -> None:
        super().__init__(f"unknown provider: {provider}")
        self.provider = provider


class LocationMissingError(Exception):
    def __init__(self, provider: Provider) -> None:
        super().__init__(f"no location row for provider: {provider.value}")
        self.provider = provider
