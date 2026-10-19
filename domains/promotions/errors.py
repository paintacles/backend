"""Promotion domain errors. Customer-facing ones say as little as is useful: a code that does
not work is `CodeInvalidError` whatever the reason, so codes and qualifications cannot be probed."""

from uuid import UUID


class PromotionNotFoundError(Exception):
    def __init__(self, promotion_id: UUID) -> None:
        super().__init__(f"promotion not found: {promotion_id}")
        self.promotion_id = promotion_id


class PromotionCodeTakenError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(f"promotion code already in use: {code}")
        self.code = code


class PromotionWindowError(Exception):
    """The dates break the rules. `code` is one of: promotion_ended, promotion_ttl_too_long,
    promotion_window_inverted."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PromotionLockedError(Exception):
    """Fields that change the deal cannot be edited once the promotion is active."""

    def __init__(self, fields: list[str]) -> None:
        super().__init__("these fields can only be changed while the promotion is a draft")
        self.fields = fields


class PromotionStateError(Exception):
    def __init__(self, promotion_id: UUID, status: str, wanted: str) -> None:
        super().__init__(f"promotion is {status}: it cannot become {wanted}")
        self.promotion_id = promotion_id
        self.status = status
        self.wanted = wanted


class CodeInvalidError(Exception):
    """The code does not work for this customer. Deliberately one error for every reason
    (unknown, not started, ended, used up, not theirs, not qualified)."""

    def __init__(self) -> None:
        super().__init__("this code is not valid")


class PromotionNotApplicableError(Exception):
    """A valid code that this cart cannot use. Only raised for a code the customer is
    entitled to, so the reason leaks nothing."""

    def __init__(self, reason: str, min_subtotal_minor: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.min_subtotal_minor = min_subtotal_minor


class PromotionHoldLapsedError(Exception):
    """An unpaid order's place in its promotion was given back and is not available any more
    (the promotion ended, ran out, or the coupon was spent elsewhere). The order cannot be paid
    at the discounted price: cancel it and check out again."""

    def __init__(self, order_id: UUID) -> None:
        super().__init__(f"the offer on order {order_id} is no longer available")
        self.order_id = order_id


class GrantExistsError(Exception):
    def __init__(self, promotion_id: UUID, customer_id: UUID) -> None:
        super().__init__("this customer already holds a coupon from this promotion")
        self.promotion_id = promotion_id
        self.customer_id = customer_id


class GrantNotFoundError(Exception):
    def __init__(self, grant_id: UUID) -> None:
        super().__init__(f"coupon not found: {grant_id}")
        self.grant_id = grant_id


class GrantStateError(Exception):
    def __init__(self, grant_id: UUID, status: str) -> None:
        super().__init__(f"coupon is {status}: only an unused coupon can be revoked")
        self.grant_id = grant_id
        self.status = status


class RecipientNotFoundError(Exception):
    def __init__(self, customer_id: UUID) -> None:
        super().__init__(f"customer not found: {customer_id}")
        self.customer_id = customer_id


class PromotionTermsError(Exception):
    """The terms do not add up (for example a percent promotion with a fixed amount)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)


class PromotionScopeError(Exception):
    """Some collections or products named in the scope do not exist."""

    def __init__(self, ids: list[UUID]) -> None:
        super().__init__("some collections or products in scope_ids do not exist")
        self.ids = ids
