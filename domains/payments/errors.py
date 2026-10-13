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
