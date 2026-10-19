"""The review state machine and time rules: pure functions, no IO."""

from datetime import UTC, datetime, timedelta

from core.config import review_edit_days, review_window_days
from domains.reviews.models import ReviewStatus

# Every status keeps its row. A moderator can reverse a decision, but a hidden review can only
# come back as approved (it was good enough once), never be re-queued.
ALLOWED: dict[ReviewStatus, set[ReviewStatus]] = {
    ReviewStatus.PENDING: {ReviewStatus.APPROVED, ReviewStatus.REJECTED},
    ReviewStatus.APPROVED: {ReviewStatus.HIDDEN, ReviewStatus.PENDING},
    ReviewStatus.REJECTED: {ReviewStatus.APPROVED, ReviewStatus.PENDING},
    ReviewStatus.HIDDEN: {ReviewStatus.APPROVED},
}

ANONYMOUS_NAME = "Verified buyer"


def window_closes(opens_at: datetime) -> datetime:
    return opens_at + timedelta(days=review_window_days())


def edit_deadline(submitted_at: datetime) -> datetime:
    return submitted_at + timedelta(days=review_edit_days())


def counts_in_rating(status: ReviewStatus) -> bool:
    """Only approved reviews are part of the product's average."""
    return status == ReviewStatus.APPROVED


def aggregate_delta(old: ReviewStatus, new: ReviewStatus) -> int:
    """+1 when a review enters the rating, -1 when it leaves, 0 otherwise."""
    return int(counts_in_rating(new)) - int(counts_in_rating(old))


def public_name(first_name: str | None, last_name: str | None) -> str:
    """First name and last initial ("Ada L."); just the first name when there is no surname;
    "Verified buyer" when the customer gave neither. Never the full surname or the email."""
    first = " ".join((first_name or "").split())[:40]
    last = " ".join((last_name or "").split())
    if not first:
        return ANONYMOUS_NAME
    return f"{first} {last[0].upper()}." if last else first


def aware(moment: datetime) -> datetime:
    """The moment as UTC-aware. SQLite hands back naive datetimes for timezone-aware columns,
    PostgreSQL does not; every Python-side comparison goes through this."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
