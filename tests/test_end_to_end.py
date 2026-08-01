"""The vertical slice, end to end.

Books in, decisions out, funnel queryable. This is what makes the slice
demoable: it is the smallest complete path through the system, and it is the
same path the verdict will eventually be computed along.
"""

from decimal import Decimal

from arb.book import Venue
from arb.events import BookUpdate
from arb.fees import Category
from arb.reducer import MatchedPair, initial_state, step
from arb.store import DecisionStore
from helpers import book

PAIR = MatchedPair(
    pair_id="cpi-above-3",
    kalshi_market_id="KXCPI-ABOVE3",
    polymarket_market_id="0xcpi",
    category=Category.ECONOMICS,
)


def run(quotes: list[tuple[Venue, str, str, int, int]]) -> DecisionStore:
    """Feed a sequence of quotes through the reducer into a fresh store."""
    state = initial_state(pairs=[PAIR])
    store = DecisionStore.in_memory()
    for venue, market_id, ask, size, at_ms in quotes:
        state, actions = step(
            state,
            BookUpdate(
                at_ms=at_ms,
                book=book(venue, market_id, ask, size, received_ts_ms=at_ms),
            ),
        )
        store.apply(actions)
    return store


def test_a_profitable_pair_is_evaluated_sized_and_stored() -> None:
    store = run(
        [
            (Venue.KALSHI, PAIR.kalshi_market_id, "0.40", 100, 1_000),
            (Venue.POLYMARKET, PAIR.polymarket_market_id, "0.55", 100, 1_000),
        ]
    )
    accepted = [r for r in store.all_records() if r.accepted]
    assert len(accepted) == 1
    assert accepted[0].contracts == 100
    assert accepted[0].total_net_profit > 0


def test_the_funnel_counts_both_halves_of_the_denominator() -> None:
    """One quote arrives before its counterparty, so the first look is a miss."""
    store = run(
        [
            (Venue.KALSHI, PAIR.kalshi_market_id, "0.40", 100, 1_000),
            (Venue.POLYMARKET, PAIR.polymarket_market_id, "0.55", 100, 1_000),
        ]
    )
    assert store.counts_by_reason() == {"missing_book": 1, "accepted": 1}


def test_an_unprofitable_market_records_a_rejection_rather_than_nothing() -> None:
    store = run(
        [
            (Venue.KALSHI, PAIR.kalshi_market_id, "0.48", 100, 1_000),
            (Venue.POLYMARKET, PAIR.polymarket_market_id, "0.50", 100, 1_000),
        ]
    )
    assert store.counts_by_reason() == {"missing_book": 1, "no_profitable_size": 1}
    rejection = store.all_records()[-1]
    assert rejection.gross_edge == Decimal("0.02")
    assert rejection.net_edge_per_contract is not None
    assert rejection.net_edge_per_contract < 0


def test_stale_data_is_rejected_rather_than_traded() -> None:
    store = run(
        [
            (Venue.KALSHI, PAIR.kalshi_market_id, "0.40", 100, 1_000),
            (Venue.POLYMARKET, PAIR.polymarket_market_id, "0.55", 100, 9_000),
        ]
    )
    assert "accepted" not in store.counts_by_reason()
    assert store.all_records()[-1].skew_ms == 8_000
