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
    def __init__(self, payment_id: UUID, limit: int) -> None:
        super().__init__(f"too many open refund requests (limit {limit}): {payment_id}")
        self.payment_id = payment_id
        self.limit = limit


class RefundNotConfirmedError(Exception):
    def __init__(self) -> None:
        super().__init__("confirmed must be true: refunds need explicit second intent")
