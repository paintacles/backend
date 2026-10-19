"""A customer's saved variants.

One row per (customer, variant): the size and colour the customer picked is what is saved, not
the product. `restocked_at` is stamped by the availability sync when the variant comes back, and
`notified_at` by the weekly digest, so "back in stock and not yet told" is a comparison of the two.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin


class WishlistItem(IdMixin, Base):
    __tablename__ = "wishlist_items"
    __table_args__ = (
        UniqueConstraint("customer_id", "variant_id", name="uq_wishlist_customer_variant"),
        # The digest scans only rows with something to say.
        Index(
            "ix_wishlist_items_restocked",
            "restocked_at",
            postgresql_where=text("restocked_at IS NOT NULL"),
            sqlite_where=text("restocked_at IS NOT NULL"),
        ),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("variants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    restocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
