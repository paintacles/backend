"""The arithmetic of a discount. Pure: no I/O, so the same cart gets the same discount whether it
is being previewed or paid for.

What this guarantees, whatever the promotion says:
- Shipping and tax are never discounted; only item lines are.
- No line is ever sold for less than it costs us to make. A line we cannot cost (no recorded
  cost) is not discounted at all, because we cannot prove the discount is safe.
- The items never come to less than the minimum charge after a discount, whatever a line costs
  (a cost of zero cannot make a free sale).
- Cents add up exactly: the per-line discounts sum to the discount, with leftover cents given
  out in a fixed order, so a later per-line refund or return is exact.

When the cost floor trims a discount the caller is told (`limited`) and shows the customer a
fixed, neutral notice. The floor itself, and the cost behind it, never leave the server.
"""

from dataclasses import dataclass, field

from shared.fx import FxRate, convert_usd_minor

LIMITED_NOTICE = (
    "This offer has a maximum saving on some items in your cart. Your discount has been adjusted."
)


@dataclass(frozen=True)
class Terms:
    """What a promotion offers, as the arithmetic needs it (USD amounts are converted here)."""

    kind: str  # "percent" | "fixed_amount"
    percent_bp: int | None = None
    amount_usd_minor: int | None = None
    max_discount_usd_minor: int | None = None
    min_subtotal_usd_minor: int | None = None


@dataclass(frozen=True)
class DiscountLine:
    """One cart line in the order's currency. `cost_unit_minor` is what a unit costs us, in the
    same currency, or None when unknown. `eligible` is whether the promotion's scope reaches it."""

    key: str
    quantity: int
    unit_minor: int
    cost_unit_minor: int | None
    eligible: bool

    @property
    def total(self) -> int:
        return self.quantity * self.unit_minor

    @property
    def room(self) -> int:
        """The most this line can be discounted: everything above what it costs to make."""
        if not self.eligible or self.cost_unit_minor is None:
            return 0
        return max(0, self.total - self.quantity * self.cost_unit_minor)


@dataclass
class DiscountResult:
    total_minor: int = 0
    by_key: dict[str, int] = field(default_factory=dict)
    limited: bool = False
    # Why nothing was discounted, when that is the outcome: "min_subtotal" or "no_eligible_items".
    reason: str | None = None
    min_subtotal_minor: int | None = None


def _share(target: int, lines: list[DiscountLine]) -> dict[str, int]:
    """Split `target` over the lines in proportion to their totals, never past a line's room.
    Whole units first, then leftover minor units one at a time to the lines with the largest
    remainders (ties by key). `target` must not exceed the lines' combined room."""
    alloc = {line.key: 0 for line in lines}
    remaining = target
    active = [line for line in lines if line.room > 0]
    while remaining > 0 and active:
        weight = sum(line.total for line in active)
        remainders: list[tuple[int, str]] = []
        spent = 0
        for line in active:
            exact = remaining * line.total
            take = min(exact // weight, line.room - alloc[line.key])
            alloc[line.key] += take
            spent += take
            remainders.append((-(exact % weight), line.key))
        remaining -= spent
        # Hand out what is left one unit at a time, largest remainder first.
        by_key = {line.key: line for line in active}
        for _, key in sorted(remainders):
            if remaining == 0:
                break
            if alloc[key] < by_key[key].room:
                alloc[key] += 1
                remaining -= 1
        active = [line for line in active if alloc[line.key] < line.room]
    return alloc


def compute(
    terms: Terms, lines: list[DiscountLine], fx: FxRate | None, min_charge_minor: int = 0
) -> DiscountResult:
    """The discount for these lines. `fx` converts the promotion's USD amounts to the order's
    currency (None means the order is in USD). `min_charge_minor` is the least the items may come
    to once discounted, in the same currency."""
    subtotal = sum(line.total for line in lines)
    if terms.min_subtotal_usd_minor is not None:
        needed = convert_usd_minor(terms.min_subtotal_usd_minor, fx)
        if subtotal < needed:
            return DiscountResult(reason="min_subtotal", min_subtotal_minor=needed)
    eligible = [line for line in lines if line.eligible]
    eligible_total = sum(line.total for line in eligible)
    if not eligible or eligible_total == 0:
        return DiscountResult(reason="no_eligible_items")

    if terms.kind == "percent":
        assert terms.percent_bp is not None
        wanted = eligible_total * terms.percent_bp // 10_000
        if terms.max_discount_usd_minor is not None:
            wanted = min(wanted, convert_usd_minor(terms.max_discount_usd_minor, fx))
    else:
        assert terms.amount_usd_minor is not None
        wanted = min(convert_usd_minor(terms.amount_usd_minor, fx), eligible_total)

    room = sum(line.room for line in eligible)
    granted = min(wanted, room, max(0, subtotal - min_charge_minor))
    by_key = _share(granted, eligible) if granted > 0 else {}
    return DiscountResult(
        total_minor=granted,
        by_key={k: v for k, v in by_key.items() if v > 0},
        limited=granted < wanted,
    )
