"""Artwork assets: immutable, content-addressed revisions.

Every upload is validated (type, size), hashed (SHA-256), and stored under
an immutable content-addressed key, so identical bytes share one stored
object. Each owner still gets its OWN row per revision: uploading the same
bytes to a second variant, or re-uploading an older file, creates a new
revision for that owner. Frozen order snapshots reference old rows forever.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base, IdMixin, TimestampMixin


class ArtworkAsset(IdMixin, TimestampMixin, Base):
    __tablename__ = "artwork_assets"

    # What this revision was uploaded for (product art, order print file…).
    owner_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    # Not unique: the object is shared across owners and revisions (see module docstring).
    storage_key: Mapped[str] = mapped_column(String(1024), index=True, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    width_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height_px: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    # Product artwork only: which print position (front, back, ...) this file fills.
    # Each (owner, placement) has its own revision history; the newest row is current.
    placement: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Where the bytes came from: an admin upload, or fetched from the print provider.
    # A provider sync never replaces a newer admin upload.
    source: Mapped[str] = mapped_column(String(16), nullable=False, server_default="admin")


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


class GrantStatus(str, enum.Enum):
    PENDING = "pending"  # URL issued, nothing registered yet
    FINALIZED = "finalized"  # object inspected and registered as an artwork revision
    REJECTED = "rejected"  # object failed inspection and was deleted
    EXPIRED = "expired"  # never finalized in time; object deleted


class UploadGrant(IdMixin, TimestampMixin, Base):
    """A signed browser-to-R2 upload and what it is for.

    The grant is the only way an object under `uploads/` becomes artwork: finalize
    inspects the stored bytes (type, size, pixels), hashes them, and copies them to
    their immutable content-addressed key. Nothing uploaded through a grant is
    trusted before that.
    """

    __tablename__ = "upload_grants"

    storage_key: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    owner_type: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    # Product artwork only: the print position the finished file will fill.
    placement: Mapped[str | None] = mapped_column(String(32), nullable=True)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[GrantStatus] = mapped_column(
        Enum(GrantStatus, name="upload_grant_status"),
        nullable=False,
        default=GrantStatus.PENDING,
        index=True,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    asset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("artwork_assets.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)


class OrderPrintFile(IdMixin, TimestampMixin, Base):
    """What fulfillment will send for an order line, frozen at checkout.

    The provider variant id and mapped print-file URLs are copied from the variant
    mapping when the order is created. The mapping is editable at any time; an
    order already sold must not print differently because an admin edited it later.
    One row per order item, written once, never updated. A line may also have
    OrderArtwork (uploaded artwork); that takes precedence over `urls`.
    """

    __tablename__ = "order_print_files"

    order_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("order_items.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_variant_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    urls: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    provider_refs: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
