"""Billing domain errors."""

from uuid import UUID


class CardNotFoundError(Exception):
    """Unknown, deleted, expired or foreign card. One error for all: no oracle."""

    def __init__(self, card_id: UUID) -> None:
        super().__init__(f"card not found: {card_id}")
        self.card_id = card_id


class InvoiceNotFoundError(Exception):
    def __init__(self, ref: UUID) -> None:
        super().__init__(f"invoice not found: {ref}")
        self.ref = ref


class InvoiceMismatchError(Exception):
    """Order snapshot does not balance. Blocks the confirm: money without a valid invoice."""

    def __init__(self, order_id: UUID, detail: str) -> None:
        super().__init__(f"invoice does not balance for order {order_id}: {detail}")
        self.order_id = order_id


class CreditNoteInvariantError(Exception):
    def __init__(self, invoice_id: UUID, detail: str) -> None:
        super().__init__(f"credit note invariant violated for invoice {invoice_id}: {detail}")
        self.invoice_id = invoice_id
