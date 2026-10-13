"""Inventory persistence: provider-locations, SKU items, per-location levels.

Each POD provider is exactly one Location. Levels are reconciled snapshots
(webhooks + bounded polling), never live reads on the request path.
"""

import enum
import uuid

from sqlalchemy import Enum, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.base import Base, IdMixin, TimestampMixin


class Provider(str, enum.Enum):
    PRINTIFY = "printify"
    PRINTFUL = "printful"


class Location(IdMixin, TimestampMixin, Base):
    __tablename__ = "locations"

    provider: Mapped[Provider] = mapped_column(
        Enum(Provider, name="provider"), unique=True, nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    external_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)

    levels: Mapped[list[InventoryLevel]] = relationship(back_populates="location")


class InventoryItem(IdMixin, TimestampMixin, Base):
    __tablename__ = "inventory_items"

    sku: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("variants.id", ondelete="SET NULL"), nullable=True
    )

    levels: Mapped[list[InventoryLevel]] = relationship(
        back_populates="item", cascade="all, delete-orphan"
    )


class InventoryLevel(IdMixin, TimestampMixin, Base):
    __tablename__ = "inventory_levels"
    __table_args__ = (UniqueConstraint("item_id", "location_id", name="uq_levels_item_location"),)

    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inventory_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("locations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    item: Mapped[InventoryItem] = relationship(back_populates="levels")
    location: Mapped[Location] = relationship(back_populates="levels")
