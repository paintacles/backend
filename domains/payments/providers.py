"""PSP port. Core money logic depends on this Protocol, never on a vendor
SDK or payload shape. TestProvider settles instantly (dev/test); the
Flutterwave v4 adapter lives in domains/payments/flutterwave/ and is chosen
by domains/payments/registry.py without touching services.

Card data (CardDetails, Authorization) uses SecretStr so it cannot leak via
repr, logs, or model_dump(mode="json"). It is passed to the adapter, encrypted
there, and never persisted.
"""

from datetime import UTC, datetime
from typing import Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from shared.providers import ProviderNotFound

ChargeState = Literal["succeeded", "failed", "requires_action", "pending"]
RefundState = Literal["pending", "succeeded", "failed"]


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


class CardDetails(BaseModel):
    """Raw card input. Validated at the boundary, never stored or logged."""

    model_config = ConfigDict(extra="forbid")

    number: SecretStr
    expiry_month: SecretStr
    expiry_year: SecretStr
    cvv: SecretStr

    @field_validator("number")
    @classmethod
    def _number(cls, v: SecretStr) -> SecretStr:
        digits = "".join(ch for ch in v.get_secret_value() if ch not in " -")
        if not digits.isascii() or not digits.isdigit() or not 12 <= len(digits) <= 19:
            raise ValueError("invalid card number")
        if not _luhn_ok(digits):
            raise ValueError("invalid card number")
        return SecretStr(digits)

    @field_validator("cvv")
    @classmethod
    def _cvv(cls, v: SecretStr) -> SecretStr:
        raw = v.get_secret_value()
        if not raw.isascii() or not raw.isdigit() or len(raw) not in (3, 4):
            raise ValueError("invalid security code")
        return v

    @model_validator(mode="after")
    def _expiry(self) -> Self:
        month_raw = self.expiry_month.get_secret_value()
        year_raw = self.expiry_year.get_secret_value()
        if not (month_raw.isascii() and month_raw.isdigit() and 1 <= int(month_raw) <= 12):
            raise ValueError("invalid expiry month")
        if not (year_raw.isascii() and year_raw.isdigit() and len(year_raw) in (2, 4)):
            raise ValueError("invalid expiry year")
        month = int(month_raw)
        year = int(year_raw) + (2000 if len(year_raw) == 2 else 0)
        now = datetime.now(UTC)
        if (year, month) < (now.year, now.month):
            raise ValueError("card has expired")
        # Normalize: 2-digit month, 4-digit year (adapters derive their wire form).
        self.expiry_month = SecretStr(f"{month:02d}")
        self.expiry_year = SecretStr(str(year))
        return self

    @property
    def last4(self) -> str:
        return self.number.get_secret_value()[-4:]


AVS_FIELDS = frozenset({"line1", "city", "state", "country", "postal_code"})
AVS_MAX_CHARS = 100  # the address is forwarded to the provider: nothing unbounded goes through


class Authorization(BaseModel):
    """Customer-supplied proof for a pending charge: PIN, OTP or AVS address."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["pin", "otp", "avs"]
    pin: SecretStr | None = None
    otp: SecretStr | None = None
    address: dict[str, str] | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.type == "pin":
            pin = self.pin.get_secret_value() if self.pin else ""
            if not (pin.isascii() and pin.isdigit() and len(pin) in (4, 6)):
                raise ValueError("pin must be 4 or 6 digits")
        elif self.type == "otp":
            otp = self.otp.get_secret_value() if self.otp else ""
            if not (otp.isascii() and otp.isdigit() and 4 <= len(otp) <= 8):
                raise ValueError("otp must be 4 to 8 digits")
        else:
            if not self.address or not AVS_FIELDS <= self.address.keys():
                raise ValueError("avs requires line1, city, state, country, postal_code")
            if self.address.keys() - AVS_FIELDS:
                raise ValueError("avs accepts only line1, city, state, country, postal_code")
            if not all(self.address[k].strip() for k in AVS_FIELDS):
                raise ValueError("avs address fields must not be empty")
            if any(len(self.address[k]) > AVS_MAX_CHARS for k in AVS_FIELDS):
                raise ValueError(f"avs address fields are at most {AVS_MAX_CHARS} characters")
            if len(self.address["country"]) != 2:
                raise ValueError("avs country must be ISO 3166 alpha-2")
        return self


class ChargeCustomer(BaseModel):
    ref: str  # our customer id (idempotency anchor for provider customer creation)
    email: str
    first_name: str | None = None
    last_name: str | None = None
    provider_customer_id: str | None = None  # known mapping, if any


class ChargeRequest(BaseModel):
    amount_minor: int = Field(..., gt=0)
    currency: str
    reference: str
    customer: ChargeCustomer
    card: CardDetails | None = None
    payment_method_id: str | None = None  # saved card token

    @model_validator(mode="after")
    def _one_instrument(self) -> Self:
        if (self.card is None) == (self.payment_method_id is None):
            raise ValueError("exactly one of card or payment_method_id is required")
        return self


class PaymentMethodInfo(BaseModel):
    """Provider token plus display fields. Safe to persist."""

    id: str
    last4: str | None = None
    expiry_month: int | None = None
    expiry_year: int | None = None
    network: str | None = None


class ChargeResult(BaseModel):
    status: ChargeState
    provider_ref: str | None = None  # charge id
    failure: str | None = None  # safe, short reason code (no provider free text)
    next_action: dict | None = None
    fee_minor: int | None = None
    provider_customer_id: str | None = None
    payment_method: PaymentMethodInfo | None = None
    raw: dict = Field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "succeeded"


class ChargeSnapshot(BaseModel):
    """Authoritative provider read of a charge, used to confirm payments."""

    provider_ref: str
    status: Literal["succeeded", "pending", "failed", "voided"]
    amount_minor: int
    currency: str
    reference: str
    fee_minor: int | None = None
    raw: dict = Field(default_factory=dict)


class RefundResult(BaseModel):
    status: RefundState
    provider_ref: str | None = None  # refund id
    failure: str | None = None
    raw: dict = Field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "succeeded"


class RefundSnapshot(BaseModel):
    provider_ref: str
    status: RefundState
    amount_minor: int
    charge_id: str
    raw: dict = Field(default_factory=dict)


class PaymentProvider(Protocol):
    name: str

    async def charge(self, *, request: ChargeRequest) -> ChargeResult:
        """Create the charge. Deferred outcomes come back as requires_action/pending."""
        ...

    async def continue_charge(
        self,
        *,
        charge_id: str,
        reference: str,
        step: str,
        currency: str,
        authorization: Authorization,
    ) -> ChargeResult: ...

    async def fetch_charge(self, *, charge_id: str, single_attempt: bool = False) -> ChargeSnapshot:
        """Authoritative read. single_attempt: no retries (serverless webhook path)."""
        ...

    async def find_charge_by_reference(
        self, *, reference: str, single_attempt: bool = False
    ) -> ChargeSnapshot | None: ...

    async def refund(
        self,
        *,
        charge_id: str,
        amount_minor: int,
        currency: str,
        reason: str,
        idempotency_ref: str,
    ) -> RefundResult: ...

    async def fetch_refund(
        self, *, refund_id: str, currency: str, single_attempt: bool = False
    ) -> RefundSnapshot: ...


# Magic PAN for TestProvider: any card ending 0002 declines.
TEST_DECLINE_SUFFIX = "0002"


class TestProvider:
    """Dev/test PSP: approves everything except cards ending 0002. Never prod."""

    __test__ = False  # not a pytest class
    name = "test"

    def __init__(self) -> None:
        self._charges: dict[str, ChargeSnapshot] = {}

    async def charge(self, *, request: ChargeRequest) -> ChargeResult:
        customer_id = request.customer.provider_customer_id or f"test_cus_{request.customer.ref}"
        if request.card is not None:
            method = PaymentMethodInfo(
                id=f"test_pm_{request.reference}",
                last4=request.card.last4,
                expiry_month=int(request.card.expiry_month.get_secret_value()),
                expiry_year=int(request.card.expiry_year.get_secret_value()),
                network="TEST",
            )
            if request.card.last4 == TEST_DECLINE_SUFFIX:
                return ChargeResult(
                    status="failed",
                    failure="declined",
                    provider_customer_id=customer_id,
                    raw={"mode": "test"},
                )
        else:
            method = PaymentMethodInfo(id=request.payment_method_id or "")
        charge_id = f"test_{request.reference}"
        self._charges[charge_id] = ChargeSnapshot(
            provider_ref=charge_id,
            status="succeeded",
            amount_minor=request.amount_minor,
            currency=request.currency,
            reference=request.reference,
            fee_minor=0,
            raw={"mode": "test"},
        )
        return ChargeResult(
            status="succeeded",
            provider_ref=charge_id,
            provider_customer_id=customer_id,
            payment_method=method,
            raw={"mode": "test"},
        )

    async def continue_charge(
        self,
        *,
        charge_id: str,
        reference: str,
        step: str,
        currency: str,
        authorization: Authorization,
    ) -> ChargeResult:
        _ = (reference, step, currency, authorization)
        return ChargeResult(status="succeeded", provider_ref=charge_id, raw={"mode": "test"})

    async def fetch_charge(self, *, charge_id: str, single_attempt: bool = False) -> ChargeSnapshot:
        try:
            return self._charges[charge_id]
        except KeyError:
            raise ProviderNotFound(f"test charge not found: {charge_id}") from None

    async def find_charge_by_reference(
        self, *, reference: str, single_attempt: bool = False
    ) -> ChargeSnapshot | None:
        for snap in self._charges.values():
            if snap.reference == reference:
                return snap
        return None

    async def refund(
        self,
        *,
        charge_id: str,
        amount_minor: int,
        currency: str,
        reason: str,
        idempotency_ref: str,
    ) -> RefundResult:
        _ = (amount_minor, currency)
        return RefundResult(
            status="succeeded",
            provider_ref=f"test_rf_{idempotency_ref}",
            raw={"mode": "test", "reason": reason, "charge": charge_id},
        )

    async def fetch_refund(
        self, *, refund_id: str, currency: str, single_attempt: bool = False
    ) -> RefundSnapshot:
        raise NotImplementedError("TestProvider settles synchronously; nothing to fetch")
