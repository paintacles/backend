"""Payment domain errors."""

from uuid import UUID


class PaymentNotFoundError(Exception):
    def __init__(self, payment_id: UUID) -> None:
        super().__init__(f"payment not found: {payment_id}")
        self.payment_id = payment_id


class OrderNotPayableError(Exception):
    def __init__(self, order_id: UUID, status: str) -> None:
        super().__init__(f"order not payable in status {status}: {order_id}")
        self.order_id = order_id
        self.status = status


class RefundNotAllowedError(Exception):
    def __init__(self, payment_id: UUID, status: str) -> None:
        super().__init__(f"refund not allowed in status {status}: {payment_id}")
        self.payment_id = payment_id
        self.status = status


class OverRefundError(Exception):
    def __init__(self, payment_id: UUID, amount: int, refunded: int, total: int) -> None:
        super().__init__(f"refund {amount} exceeds remaining {total - refunded}: {payment_id}")
        self.payment_id = payment_id


class PaymentInProgressError(Exception):
    """A charge attempt is already in flight for this order (or its outcome is unknown)."""

    def __init__(self, payment_id: UUID) -> None:
        super().__init__(f"payment attempt already in progress: {payment_id}")
        self.payment_id = payment_id


class TooManyAttemptsError(Exception):
    def __init__(self, payment_id: UUID, limit: int) -> None:
        super().__init__(f"payment attempt limit {limit} reached: {payment_id}")
        self.payment_id = payment_id
        self.limit = limit


class PaymentNotAwaitingActionError(Exception):
    def __init__(self, payment_id: UUID, status: str) -> None:
        super().__init__(f"payment is not awaiting authorization (status {status}): {payment_id}")
        self.payment_id = payment_id
        self.status = status


class AuthorizationMismatchError(Exception):
    """The submitted authorization type is not what the provider asked for."""

    def __init__(self, payment_id: UUID, expected: str | None) -> None:
        super().__init__(
            f"authorization type mismatch (expected {expected or 'none'}): {payment_id}"
        )
        self.payment_id = payment_id
        self.expected = expected


class PaymentProviderUnavailableError(Exception):
    """Provider call failed with an unknown outcome. Intent is durable; the sweep resolves it."""

    def __init__(self, payment_id: UUID) -> None:
        super().__init__(
            f"payment provider unavailable, outcome pending reconciliation: {payment_id}"
        )
        self.payment_id = payment_id


class AuthorizationRejectedError(Exception):
    """The provider refused the submitted PIN/OTP/AVS. The payment stays awaiting action."""

    def __init__(self, payment_id: UUID, code: str) -> None:
        super().__init__(
            f"authorization rejected by provider ({code or 'unspecified'}): {payment_id}"
        )
        self.payment_id = payment_id
        self.code = code


class PaymentUnderReviewError(Exception):
    """A provider charge disagrees with our order (amount/currency/reference). Money may
    have moved, so the payment is frozen until an operator resolves it: no retries."""

    def __init__(self, payment_id: UUID) -> None:
        super().__init__(f"payment is under review: {payment_id}")
        self.payment_id = payment_id


class RefundRequestNotFoundError(Exception):
    def __init__(self, request_id: UUID) -> None:
        super().__init__(f"refund request not found: {request_id}")
        self.request_id = request_id


class RefundRequestNotOpenError(Exception):
    """Already decided or cancelled. Decisions are final; nothing is decided twice."""

    def __init__(self, request_id: UUID, status: str) -> None:
        super().__init__(f"refund request is {status}, not open: {request_id}")
        self.request_id = request_id
        self.status = status


class TooManyRefundRequestsError(Exception):
    def __init__(self, payment_id: UUID, limit: int, *, per_day: bool = False) -> None:
        what = "refund requests in 24 hours" if per_day else "open refund requests"
        super().__init__(f"too many {what} (limit {limit}): {payment_id}")
        self.payment_id = payment_id
        self.limit = limit


class RefundNotConfirmedError(Exception):
    def __init__(self) -> None:
        super().__init__("confirmed must be true: refunds need explicit second intent")


class PaymentReviewNotFoundError(Exception):
    def __init__(self, review_id: UUID) -> None:
        super().__init__(f"payment review not found: {review_id}")
        self.review_id = review_id


class PaymentReviewNotOpenError(Exception):
    """Already decided, or a refund is in flight. A review is decided once at a time."""

    def __init__(self, review_id: UUID, status: str) -> None:
        super().__init__(f"payment review is {status}, not open: {review_id}")
        self.review_id = review_id
        self.status = status


class ChargeNotRefundableError(Exception):
    """The provider no longer shows the charge as captured for the amount we flagged, so
    sending a refund would be a guess. Nothing was changed."""

    def __init__(self, review_id: UUID, provider_status: str) -> None:
        super().__init__(
            f"provider reports the charge as {provider_status}, not the captured amount "
            f"we flagged: {review_id}"
        )
        self.review_id = review_id
        self.provider_status = provider_status


class ReviewRefundUnsupportedError(Exception):
    """Paintacles cannot refund this charge itself (zero amount, or a currency other than the
    order's). The operator handles it at the provider and closes the review as external."""

    def __init__(self, review_id: UUID, why: str) -> None:
        super().__init__(f"cannot refund this charge from Paintacles ({why}): {review_id}")
        self.review_id = review_id
        self.why = why


class ChargeCheckUnavailableError(PaymentProviderUnavailableError):
    """The provider could not be asked before deciding. NOTHING was recorded; retry freely."""

    def __init__(self, payment_id: UUID) -> None:
        super().__init__(payment_id)


class OfflinePaymentNotAllowedError(Exception):
    """The order is not an admin-created order waiting for payment with no payment in the way."""

    def __init__(self, order_id: UUID, state: str) -> None:
        super().__init__(f"an offline payment cannot be recorded ({state}): {order_id}")
        self.order_id = order_id
        self.state = state


class OfflineReferenceReusedError(Exception):
    """The reference was already used to pay another order: one transfer pays one order."""

    def __init__(self, order_id: UUID) -> None:
        super().__init__(f"this reference already paid another order: {order_id}")
        self.order_id = order_id


class ManualRefundNotPendingError(Exception):
    """The transaction is not a manual refund still waiting for the owner to send the money."""

    def __init__(self, transaction_id: UUID, status: str) -> None:
        super().__init__(f"not a pending manual refund (status {status}): {transaction_id}")
        self.transaction_id = transaction_id
        self.status = status


class RefundNotFoundError(Exception):
    def __init__(self, transaction_id: UUID) -> None:
        super().__init__(f"refund not found: {transaction_id}")
        self.transaction_id = transaction_id
