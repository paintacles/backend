"""Artwork assets: immutable, content-addressed revisions.

Every upload is validated (type, size), hashed (SHA-256), and stored under
an immutable key. Re-uploading the same bytes yields the same key
(deduplication). Replacing artwork always creates a NEW revision — frozen
order snapshots reference the old key forever.
"""

import uuid

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin


class ArtworkAsset(IdMixin, TimestampMixin, Base):
    __tablename__ = "artwork_assets"

    # What this revision was uploaded for (product art, order print file…).
    owner_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")


class OrderArtwork(IdMixin, TimestampMixin, Base):
    """Frozen print-file snapshot per order line. Written once at checkout,
    never updated — this is what fulfillment sends to the provider."""

    __tablename__ = "order_artwork"

    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("order_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("artwork_assets.id", ondelete="RESTRICT"), nullable=False
    )
    print_url: Mapped[str] = mapped_column(String(2048), nullable=False)
