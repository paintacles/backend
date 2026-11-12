"""Payment I/O contracts. Amounts originate server-side from the order.

Card fields are SecretStr (see providers.CardDetails): they cannot leak through
repr, logs, or JSON dumps. The client never supplies an amount, a currency, a
reference or a redirect URL.
"""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from domains.admin.schemas import ReasonedRequest
from domains.payments.providers import Authorization, CardDetails


class PaymentResponse(BaseModel):
    id: UUID
    order_id: UUID
    amount_minor: int
    currency: str
    status: str
    provider: str
    attempt: int
    failure_code: str | None
    next_action: dict | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PayOrderRequest(BaseModel):
    """Pay with a new card, or a saved one (never both, never neither)."""

    model_config = ConfigDict(extra="forbid")

    card: CardDetails | None = None
    saved_card_id: UUID | None = None
    save_card: bool = Field(False, description="Opt in to saving this card for one-click checkout")

    @model_validator(mode="after")
    def _one_instrument(self) -> Self:
        if (self.card is None) == (self.saved_card_id is None):
            raise ValueError("provide exactly one of card or saved_card_id")
        if self.save_card and self.card is None:
            raise ValueError("save_card applies to a new card only")
        return self


class AuthorizeRequest(Authorization):
    """PIN, OTP or AVS address for a payment in requires_action."""


_REASON = r"^(defect|lost|preference|cancel_pre_production)$"

# What a customer may ask for. A change of mind is not on the list: items are made to order, so
# once one is printing nothing can be resold, and a refund without a return would hand the
# customer the item and the money. `preference` stays valid for an admin's goodwill refund
# (AdminRefundCreate); `cancel_pre_production` is the system's hold cancel.
_CUSTOMER_REASON = r"^(defect|lost)$"


class RefundRequestCreate(BaseModel):
    """Asking for a refund. Nothing moves until an admin approves."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    amount_minor: int = Field(..., gt=0)
    reason: str = Field(..., pattern=_CUSTOMER_REASON)
    note: str | None = Field(None, max_length=500, description="Plain text shown to the reviewer")


class RefundRequestResponse(BaseModel):
    """Customer view: where the request stands, never internal identities."""

    id: UUID
    payment_id: UUID
    amount_minor: int
    reason: str
    note: str | None
    status: str
    decided_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminRefundRequestResponse(RefundRequestResponse):
    order_id: UUID
    payment_status: str
    requested_by: str
    decided_by: str | None
    decision_reason: str | None
    payment_transaction_id: UUID | None


class RefundDecisionRequest(BaseModel):
    """Admin decision. Reason AND explicit confirmation are mandatory (principle 9)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(..., min_length=10, max_length=1000)
    confirmed: bool = Field(..., description="Explicit second intent; must be true")


class AdminRefundCreate(RefundDecisionRequest):
    """An admin refunding directly (no customer request): same safeguards, one step."""

    amount_minor: int = Field(..., gt=0)
    refund_reason: str = Field(..., pattern=_REASON)
    note: str | None = Field(None, max_length=500)


class AdminPaymentReviewResponse(BaseModel):
    """A captured charge waiting for (or past) an operator decision. Admin only: it carries
    the provider's charge id so it can be matched against the provider dashboard."""

    id: UUID
    kind: str  # mismatch | duplicate
    status: str  # open | refunding | refunded | closed_external
    why: str
    payment_id: UUID
    order_id: UUID
    payment_status: str
    expected_minor: int  # what the order's payment should have been
    charged_minor: int  # what the provider says it captured for this charge
    charged_currency: str
    provider_charge_ref: str | None
    refund_transaction_id: UUID | None
    refund_status: str | None
    decided_by: str | None
    decision_reason: str | None
    decided_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime


class TransactionResponse(BaseModel):
    id: UUID
    kind: str
    amount_minor: int
    status: str
    reason: str | None
    reference: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OfflinePaymentRequest(ReasonedRequest):
    """An owner recording money received outside the card processor. The amount is the order
    total and is never an input."""

    method: Literal["bank_transfer", "cash", "other"]
    reference: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)
    ]


class ManualRefundSentRequest(ReasonedRequest):
    """An owner confirming they sent the money for a refund on an offline payment."""

    method: Literal["bank_transfer", "cash", "other"]
    reference: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)
    ]
