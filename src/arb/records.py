"""Decision Records — the system's actual output.

A Decision Record is written for *every* candidate evaluation, whether or not it
results in a trade. That is deliberate and it is the point of the module: a
verdict on whether this strategy works is a base rate, and a base rate needs a
denominator. Recording only the opportunities you found tells you how many you
found, never how often they occur or how close the rest came.

Records therefore carry the full economics of a rejection, not just its reason,
so the corpus can be re-analysed offline under different thresholds or a changed
fee schedule without recollecting any market data.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from arb.fees import Category


class RejectReason(Enum):
    """Why a candidate did not trade.

    Ordered from cheapest to establish to most expensive, which is also the
    order the reducer checks them in.
    """

    #: One venue has not reported a book for this pair yet.
    MISSING_BOOK = "missing_book"
    #: A book has aged past the freshness limit; its quotes cannot be trusted.
    STALE_BOOK = "stale_book"
    #: Both books are individually fresh, but too far apart in time to compare.
    #: This is the phantom-edge guard: the gap alone can manufacture a spread.
    EXCESSIVE_SKEW = "excessive_skew"
    #: One side has no asks, so the pair cannot be opened at any price.
    EMPTY_BOOK = "empty_book"
    #: Fully evaluated, but no quantity clears the fee hurdle. Includes the case
    #: where gross edge is positive and fees exceed it.
    NO_PROFITABLE_SIZE = "no_profitable_size"


@dataclass(frozen=True)
class DecisionRecord:
    """One evaluation of one pair at one instant.

    Economics fields are ``None`` only when the evaluation stopped before they
    could be computed — a missing or empty book. Once both books are present the
    figures are always recorded, including for rejections, so that a rejected
    candidate can be re-examined later.
    """

    pair_id: str
    evaluated_at_ms: int
    accepted: bool
    reason: RejectReason | None
    category: Category

    kalshi_price: Decimal | None = None
    polymarket_price: Decimal | None = None
    gross_edge: Decimal | None = None
    fee_per_contract: Decimal | None = None
    net_edge_per_contract: Decimal | None = None

    contracts: int = 0
    total_net_profit: Decimal = Decimal(0)

    kalshi_age_ms: int | None = None
    polymarket_age_ms: int | None = None
    #: Difference in local receipt age between the two books — transport lag.
    skew_ms: int | None = None
    #: Difference in the venues' own timestamps — whether the two books
    #: describe the same moment. Recorded even when it is not what gates the
    #: trade, so the choice of gate can be revisited against real data.
    venue_skew_ms: int | None = None
