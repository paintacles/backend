"""Webhook domain errors."""

from uuid import UUID


class UnknownProviderError(Exception):
    def __init__(self, provider: str) -> None:
        super().__init__(f"unknown webhook provider: {provider}")
        self.provider = provider


class BadSharedSecretError(Exception):
    def __init__(self) -> None:
        super().__init__("webhook shared secret missing or wrong")


class ClaimNotFoundError(Exception):
    def __init__(self, claim_id: UUID) -> None:
        super().__init__(f"claim not found: {claim_id}")
        self.claim_id = claim_id
