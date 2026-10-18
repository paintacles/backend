"""Promotion I/O contracts. What an admin writes, what an admin reads back, and the few fields a
customer may see. The qualification rule and the cost floor never appear in a customer shape."""

import re
from datetime import UTC, datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from domains.promotions.qualification import LOYALTY_TYPES, Qualification
from domains.promotions.rules import LIMITED_NOTICE

CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,31}$")


def normalize_code(raw: str) -> str | None:
    """The canonical form of a typed code (trimmed, upper case), or None when it could not be
    a code at all."""
    code = raw.strip().upper()
    return code if CODE_PATTERN.match(code) else None


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError("give the time with a UTC offset, for example 2026-11-01T00:00:00Z")
    return value.astimezone(UTC)


class TermsIn(BaseModel):
    """The fields that decide what the offer is."""

    kind: Literal["percent", "fixed_amount"]
    percent_bp: int | None = Field(None, ge=1, le=10_000, description="1500 means 15%")
    amount_usd_minor: int | None = Field(None, ge=1, le=100_000_000)
    max_discount_usd_minor: int | None = Field(None, ge=1, le=100_000_000)
    min_subtotal_usd_minor: int | None = Field(None, ge=1, le=100_000_000)
    scope: Literal["order", "collections", "products"] = "order"
    scope_ids: list[UUID] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _terms_consistent(self) -> Self:
        if self.kind == "percent":
            if self.percent_bp is None or self.amount_usd_minor is not None:
                raise ValueError("a percent promotion needs percent_bp and no amount_usd_minor")
        else:
            if self.amount_usd_minor is None or self.percent_bp is not None:
                raise ValueError("a fixed promotion needs amount_usd_minor and no percent_bp")
            if self.max_discount_usd_minor is not None:
                raise ValueError("max_discount_usd_minor applies to percent promotions only")
        if self.scope == "order" and self.scope_ids:
            raise ValueError("scope_ids must be empty when the scope is the whole order")
        if self.scope != "order" and not self.scope_ids:
            raise ValueError("name the collections or products this promotion covers")
        if len(set(self.scope_ids)) != len(self.scope_ids):
            raise ValueError("scope_ids lists the same id twice")
        return self


def check_audience(
    audience: str, qualification: Qualification | None, max_discoveries: int | None, announce: bool
) -> None:
    """What each audience needs and forbids. Raises ValueError with a plain reason."""
    if audience in ("public", "personal"):
        if qualification is not None:
            raise ValueError(f"a {audience} promotion has no qualification")
        if max_discoveries is not None:
            raise ValueError("max_discoveries applies to eggs only")
    if audience in ("qualified", "loyalty") and qualification is None:
        raise ValueError(f"a {audience} promotion needs a qualification")
    if audience in ("qualified", "loyalty", "public", "personal") and max_discoveries is not None:
        raise ValueError("max_discoveries applies to eggs only")
    if audience == "egg" and max_discoveries is None:
        raise ValueError("an egg needs max_discoveries (1 to 1000)")
    if audience == "loyalty" and qualification is not None:
        wrong = sorted({r.type for r in qualification.rules} - LOYALTY_TYPES)
        if wrong:
            raise ValueError(
                "loyalty rewards are for milestones and frequency; these rules are not allowed: "
                + ", ".join(wrong)
            )
    if announce and audience not in ("public", "qualified"):
        raise ValueError("announce applies to public and qualified promotions only")


class PromotionCreate(TermsIn):
    name: str = Field(..., min_length=1, max_length=120)
    title: str = Field(..., min_length=1, max_length=120)
    description: str | None = Field(None, max_length=500)
    code: str | None = Field(None, max_length=40)
    audience: Literal["public", "qualified", "loyalty", "egg", "personal"]
    starts_at: datetime | None = None
    ends_at: datetime = Field(..., description="Required. The promotion always ends.")
    total_cap: int | None = Field(None, ge=1, le=10_000_000)
    per_customer_cap: int = Field(1, ge=1, le=1000)
    # Admin only. Who qualifies (required for qualified and loyalty; optional for an egg, where
    # none means "anyone who enters the code"; not allowed for public and personal).
    qualification: Qualification | None = None
    # Eggs only: how many customers may discover it (1 to 1000).
    max_discoveries: int | None = Field(None, ge=1, le=1000)
    # Tell the customers it applies to when it is activated, and remind those who have not used
    # it halfway through and 48 hours before the end (public and qualified only). Unset: on for a
    # qualified promotion (those customers are expecting it), off for a public one (an open code
    # may be meant for one audience only).
    announce: bool | None = None

    @field_validator("name", "title")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value.strip()

    @field_validator("code")
    @classmethod
    def _code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = normalize_code(value)
        if code is None:
            raise ValueError("a code is 3 to 32 letters, digits, - or _")
        return code

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _tz(cls, value: datetime | None) -> datetime | None:
        return _aware(value)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.code is None:
            raise ValueError("this audience is applied by a code: give one")
        if self.starts_at is not None and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        if self.announce is None:
            self.announce = self.audience == "qualified"
        check_audience(self.audience, self.qualification, self.max_discoveries, self.announce)
        return self


class PromotionUpdate(BaseModel):
    """Every field optional. While the promotion is a draft any of them may change; once it is
    active only the wording, the end date and the caps can (a customer is relying on the rest)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=120)
    title: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=500)
    code: str | None = Field(None, max_length=40)
    kind: Literal["percent", "fixed_amount"] | None = None
    percent_bp: int | None = Field(None, ge=1, le=10_000)
    amount_usd_minor: int | None = Field(None, ge=1, le=100_000_000)
    max_discount_usd_minor: int | None = Field(None, ge=1, le=100_000_000)
    min_subtotal_usd_minor: int | None = Field(None, ge=1, le=100_000_000)
    scope: Literal["order", "collections", "products"] | None = None
    scope_ids: list[UUID] | None = Field(None, max_length=100)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    total_cap: int | None = Field(None, ge=1, le=10_000_000)
    per_customer_cap: int | None = Field(None, ge=1, le=1000)
    # Draft only. The audience itself cannot change: make a new promotion instead.
    qualification: Qualification | None = None
    max_discoveries: int | None = Field(None, ge=1, le=1000)
    announce: bool | None = None

    @field_validator("code")
    @classmethod
    def _code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = normalize_code(value)
        if code is None:
            raise ValueError("a code is 3 to 32 letters, digits, - or _")
        return code

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _tz(cls, value: datetime | None) -> datetime | None:
        return _aware(value)


class PromotionResponse(BaseModel):
    """The admin's view. Includes the qualification rule (PR 3), which no customer shape does."""

    id: UUID
    name: str
    title: str
    description: str | None
    code: str | None
    audience: str
    kind: str
    percent_bp: int | None
    amount_usd_minor: int | None
    max_discount_usd_minor: int | None
    min_subtotal_usd_minor: int | None
    scope: str
    scope_ids: list[UUID]
    starts_at: datetime
    ends_at: datetime
    total_cap: int | None
    per_customer_cap: int
    status: str
    # What the promotion is right now: scheduled, live, expired (draft and archived as stored).
    state: str
    activated_at: datetime | None
    qualification: dict | None
    max_discoveries: int | None
    announce: bool
    announced_at: datetime | None
    max_window_days: int
    created_by: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AudienceResponse(BaseModel):
    """How a promotion is doing, for the admin only.

    `audience` says who can use it. `qualifying_now` is how many customers meet the rule today
    (null for a promotion open to everyone). `granted` counts coupons issued or found,
    `redeemed` orders that used it (paid), `held` orders that have it but are unpaid."""

    promotion_id: UUID
    audience: str
    state: str
    qualifying_now: int | None
    # Of those, how many have agreed to promotional email (the ones an announcement can reach).
    emailable: int | None = None
    # Eggs: discoveries made and left.
    discovered: int | None = None
    discoveries_left: int | None = None
    granted: int
    unused: int
    held: int
    redeemed: int
    released: int
    as_of: datetime


class GrantCreate(BaseModel):
    customer_id: UUID
    reason: str = Field(..., min_length=3, max_length=500)
    ttl_days: int | None = Field(
        None, ge=1, le=89, description="Defaults to the rest of the promotion"
    )

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        if len(value.strip()) < 3:
            raise ValueError("say why")
        return value.strip()


class GrantRevoke(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class GrantAdminResponse(BaseModel):
    id: UUID
    promotion_id: UUID
    customer_id: UUID
    source: str
    reason: str | None
    issued_by: str
    status: str
    expires_at: datetime
    used_order_id: UUID | None
    revoked_at: datetime | None
    revoked_by: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CouponValue(BaseModel):
    kind: Literal["percent", "fixed_amount"]
    percent_bp: int | None = None
    amount_usd_minor: int | None = None


class CouponResponse(BaseModel):
    """A coupon in a customer's wallet. Nothing about why they hold it or who else does."""

    id: UUID
    code: str | None
    title: str
    description: str | None
    value: CouponValue
    expires_at: datetime
    status: Literal["available", "used", "archived"]
    archived_reason: Literal["expired", "withdrawn"] | None = None
    received_at: datetime


class CodeApply(BaseModel):
    code: str = Field(..., min_length=1, max_length=40)


class AppliedPromotion(BaseModel):
    """The promotion on a cart or quote, as a customer sees it."""

    code: str | None
    title: str
    applied: bool = True
    discount_minor: int = 0
    discount_limited: bool = False
    notice: str | None = None
    # Why a promotion that was applied no longer counts: code_invalid, no_eligible_items,
    # min_subtotal. Set only when `applied` is false.
    issue: str | None = None
    min_subtotal_minor: int | None = None

    @model_validator(mode="after")
    def _notice(self) -> Self:
        if self.discount_limited and self.notice is None:
            self.notice = LIMITED_NOTICE
        return self
