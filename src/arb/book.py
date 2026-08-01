"""Order book value types.

Books carry two timestamps rather than one, and they answer different questions.

``received_ts_ms`` is when this process saw the book, and it is what staleness
is measured from: a venue clock that drifts or lies cannot make a stale book
look fresh if freshness is judged locally.

``venue_ts_ms`` is when the venue says the book was current, and it is the only
thing that can say whether two books describe the *same moment*. Two books that
arrive together may have been current 400ms apart, and receipt time cannot see
that.

Both are therefore recorded on every evaluation. Which one gates a trade is a
threshold decision that belongs to the operator, not to this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum


class Venue(Enum):
    KALSHI = "kalshi"
    POLYMARKET = "polymarket"


@dataclass(frozen=True)
class Level:
    """One price level. ``size`` is in contracts."""

    price: Decimal
    size: int

    def __post_init__(self) -> None:
        if self.size < 0:
            raise ValueError(f"level size {self.size} is negative")
        if self.price < Decimal(0) or self.price > Decimal(1):
            raise ValueError(f"level price {self.price} is outside the unit interval")


@dataclass(frozen=True)
class Book:
    """A one-sided-or-two-sided snapshot of a single market on a single venue.

    ``asks`` must be ascending by price and ``bids`` descending. Only asks are
    consulted when opening a hold-to-settlement pair, since both legs are
    bought; bids matter for unwinding a failed leg.
    """

    venue: Venue
    market_id: str
    asks: tuple[Level, ...]
    bids: tuple[Level, ...]
    venue_ts_ms: int
    received_ts_ms: int

    def age_ms(self, now_ms: int) -> int:
        """How stale this book is, measured from local receipt."""
        return now_ms - self.received_ts_ms
