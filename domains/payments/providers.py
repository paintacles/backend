"""PSP port. Core money logic depends on this Protocol, never on a vendor
SDK. TestProvider settles instantly (dev/test); Flutterwave lands here as
a second implementation without touching services.
"""

from typing import Protocol

from pydantic import BaseModel, Field


class ChargeResult(BaseModel):
    ok: bool
    provider_ref: str | None = None
    failure: str | None = None
    raw: dict = Field(default_factory=dict)


class PaymentProvider(Protocol):
    name: str

    async def charge(self, *, amount_minor: int, currency: str, reference: str) -> ChargeResult:
        """Attempt capture. Synchronous result (deferred capture is a later slice)."""
        ...

    async def refund(
        self, *, provider_ref: str, amount_minor: int, reason: str
    ) -> ChargeResult: ...


class TestProvider:
    """Dev/test PSP: approves everything, refunds everything. Never prod."""

    name = "test"

    async def charge(self, *, amount_minor: int, currency: str, reference: str) -> ChargeResult:
        return ChargeResult(ok=True, provider_ref=f"test_{reference}", raw={"mode": "test"})

    async def refund(self, *, provider_ref: str, amount_minor: int, reason: str) -> ChargeResult:
        return ChargeResult(
            ok=True, provider_ref=f"test_rf_{provider_ref}", raw={"mode": "test", "reason": reason}
        )
