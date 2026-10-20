"""The one table analytics owns: anonymous daily visit tallies. A row is a count under four
labels, never a record of a visit, so there is no id, no timestamp and no free text."""

from datetime import date

from sqlalchemy import CheckConstraint, Date, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from core.base import Base
from domains.analytics.classify import VisitDevice, VisitSystem


def _one_of(column: str, values: list[str], name: str) -> CheckConstraint:
    listed = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({listed})", name=name)


class VisitTally(Base):
    __tablename__ = "visit_tallies"
    __table_args__ = (
        CheckConstraint("visits > 0", name="visits_positive"),
        _one_of("device", [d.value for d in VisitDevice], "device_known"),
        _one_of("system", [s.value for s in VisitSystem], "system_known"),
    )

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    device: Mapped[str] = mapped_column(String(16), primary_key=True)
    system: Mapped[str] = mapped_column(String(16), primary_key=True)
    # A two-letter code or "unknown"; the classifier is the only writer.
    country: Mapped[str] = mapped_column(String(7), primary_key=True)
    visits: Mapped[int] = mapped_column(Integer, nullable=False)
