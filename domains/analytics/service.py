"""Insight rules: the date range, the minimum group size and the median. The repository hands
over one sample per record; nothing here is stored."""

from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from domains.analytics import classify, repository
from domains.analytics.errors import InvalidRangeError
from domains.analytics.repository import Sample
from domains.analytics.schemas import InsightName, InsightResponse, InsightRow, InsightUnit

# Fewer records than this and a row could single out one customer, so it is withheld.
MIN_GROUP = 10
DEFAULT_RANGE_DAYS = 90
MAX_RANGE_DAYS = 366
# Two comparable seasons and no more; older visit tallies are deleted.
RETENTION_MONTHS = 26

_READERS = {
    InsightName.SALES_BY_COLLECTION: (repository.sales_by_collection, InsightUnit.ORDERS),
    InsightName.ORDERS_BY_COUNTRY: (repository.orders_by_country, InsightUnit.ORDERS),
    InsightName.REFUNDS_BY_REASON: (repository.refunds_by_reason, InsightUnit.REFUNDS),
    InsightName.SHIP_DAYS_BY_COUNTRY: (repository.ship_days_by_country, InsightUnit.DAYS),
    InsightName.DELIVERY_DAYS_BY_COUNTRY: (repository.delivery_days_by_country, InsightUnit.DAYS),
    InsightName.VISITS_BY_DEVICE: (repository.visits_by_device, InsightUnit.VISITS),
    InsightName.VISITS_BY_COUNTRY: (repository.visits_by_country, InsightUnit.VISITS),
}


def resolve_range(
    start: date | None, end: date | None, today: date | None = None
) -> tuple[date, date]:
    """Both ends are inclusive UTC dates. No range means the last 90 days up to today."""
    end = end or today or datetime.now(UTC).date()
    start = start or end - timedelta(days=DEFAULT_RANGE_DAYS - 1)
    if end < start:
        raise InvalidRangeError("The end date is before the start date", "end")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise InvalidRangeError(f"A range can cover at most {MAX_RANGE_DAYS} days", "start")
    return start, end


def month_of(moment: datetime) -> str:
    # The database may hand back a naive moment; every stored moment is UTC.
    aware = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return aware.astimezone(UTC).strftime("%Y-%m")


def median_days(days: list[int]) -> int:
    """Median in whole days; with an even count the mean of the middle pair, rounded half up."""
    ordered = sorted(days)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid] + 1) // 2


def withhold_small(samples: list[Sample], unit: InsightUnit) -> list[InsightRow]:
    """One row per (group, month). The minimum group size counts the records behind the row:
    the orders behind a median, or the visits a tally stands for (its sample's weight)."""
    buckets: dict[tuple[str, str], list[Sample]] = defaultdict(list)
    for sample in samples:
        buckets[(sample.group, month_of(sample.at))].append(sample)
    rows = []
    for (group, month), records in sorted(
        buckets.items(), key=lambda item: (item[0][1], item[0][0])
    ):
        total = sum(r.weight for r in records)
        if total < MIN_GROUP:
            rows.append(InsightRow(group=group, month=month, count=None, withheld=True))
            continue
        value = (
            median_days([r.days for r in records if r.days is not None])
            if unit == InsightUnit.DAYS
            else total
        )
        rows.append(InsightRow(group=group, month=month, count=value, withheld=False))
    return rows


async def compute(
    db: AsyncSession, name: InsightName, start: date | None, end: date | None
) -> InsightResponse:
    start, end = resolve_range(start, end)
    reader, unit = _READERS[name]
    # End is exclusive in the query so the last day is included whole.
    lower = datetime.combine(start, time.min, tzinfo=UTC)
    upper = datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC)
    samples = await reader(db, lower, upper)
    return InsightResponse(
        name=name, unit=unit, start=start, end=end, items=withhold_small(samples, unit)
    )


async def report_visit(
    db: AsyncSession, user_agent: str | None, headers: Mapping[str, str]
) -> None:
    """Count one visit under labels the server derived. A crawler is dropped here, and the
    caller cannot tell the difference: nothing is returned either way."""
    labels = classify.classify_agent(user_agent)
    if labels is None:
        return
    device, system = labels
    await repository.record_visit(
        db,
        datetime.now(UTC).date(),
        device.value,
        system.value,
        classify.visitor_country(headers),
    )


def retention_cutoff(today: date) -> date:
    """The first day kept: the first of the month, RETENTION_MONTHS back from this one."""
    months = today.year * 12 + (today.month - 1) - RETENTION_MONTHS
    return date(months // 12, months % 12 + 1, 1)


async def prune_visits(db: AsyncSession, today: date | None = None) -> dict:
    """Delete visit tallies older than the retention window."""
    deleted = await repository.prune_visits(db, retention_cutoff(today or datetime.now(UTC).date()))
    return {"swept": deleted}
