"""Reducer tests — the primary seam.

Every test drives the reducer with events and asserts on the returned state and
actions. Nothing reaches inside for intermediate values.

The load-bearing property here is the denominator: a rejected candidate must
still emit a Decision Record. Without that there is no base rate, and without a
base rate the system cannot produce a verdict either way.
"""

from collections.abc import Sequence
from dataclasses import replace

from arb.actions import Action, EmitDecisionRecord
from arb.book import Venue
from arb.events import BookUpdate
from arb.fees import Category
from arb.records import DecisionRecord, RejectReason
from arb.reducer import Config, MatchedPair, State, initial_state, step
from helpers import book, d, empty_book

PAIR = MatchedPair(
    pair_id="nfl-week1-home",
    kalshi_market_id="KXNFLGAME-HOME",
    polymarket_market_id="0xhome",
    category=Category.SPORTS,
)


def only_record(actions: Sequence[Action]) -> DecisionRecord:
    records = [a for a in actions if isinstance(a, EmitDecisionRecord)]
    assert len(records) == 1, f"expected exactly one record, got {len(records)}"
    return records[0].record


def feed_both(
    kalshi_price: str = "0.40",
    poly_price: str = "0.55",
    kalshi_received: int = 1_000,
    poly_received: int = 1_000,
    now_ms: int = 1_000,
    config: Config | None = None,
) -> tuple[State, Sequence[Action]]:
    state = initial_state(pairs=[PAIR])
    if config is not None:
        state = replace(state, config=config)
    state, _ = step(
        state,
        BookUpdate(
            at_ms=kalshi_received,
            book=book(Venue.KALSHI, PAIR.kalshi_market_id, kalshi_price, 100, kalshi_received),
        ),
    )
    return step(
        state,
        BookUpdate(
            at_ms=now_ms,
            book=book(Venue.POLYMARKET, PAIR.polymarket_market_id, poly_price, 100, poly_received),
        ),
    )


class TestBookStorage:
    def test_stores_the_book_it_receives(self) -> None:
        state = initial_state(pairs=[PAIR])
        updated, _ = step(
            state, BookUpdate(at_ms=1_000, book=book(Venue.KALSHI, PAIR.kalshi_market_id))
        )
        assert (Venue.KALSHI, PAIR.kalshi_market_id) in updated.books

    def test_does_not_mutate_the_state_it_was_given(self) -> None:
        state = initial_state(pairs=[PAIR])
        step(state, BookUpdate(at_ms=1_000, book=book(Venue.KALSHI, PAIR.kalshi_market_id)))
        assert state.books == {}

    def test_ignores_a_book_no_registered_pair_refers_to(self) -> None:
        state = initial_state(pairs=[PAIR])
        updated, actions = step(
            state, BookUpdate(at_ms=1_000, book=book(Venue.KALSHI, "KXUNKNOWN"))
        )
        assert list(actions) == []
        assert (Venue.KALSHI, "KXUNKNOWN") in updated.books


class TestDenominator:
    """Every evaluation is recorded, whether or not it trades."""

    def test_records_a_rejection_when_only_one_venue_has_reported(self) -> None:
        state = initial_state(pairs=[PAIR])
        _, actions = step(
            state, BookUpdate(at_ms=1_000, book=book(Venue.KALSHI, PAIR.kalshi_market_id))
        )
        record = only_record(actions)
        assert record.accepted is False
        assert record.reason is RejectReason.MISSING_BOOK

    def test_records_a_rejection_when_the_pair_is_unprofitable(self) -> None:
        _, actions = feed_both(kalshi_price="0.48", poly_price="0.50")
        record = only_record(actions)
        assert record.accepted is False
        assert record.reason is RejectReason.NO_PROFITABLE_SIZE

    def test_an_unprofitable_rejection_still_carries_the_computed_economics(self) -> None:
        """The rejection has to be analysable offline, not merely counted."""
        _, actions = feed_both(kalshi_price="0.48", poly_price="0.50")
        record = only_record(actions)
        assert record.gross_edge == d("0.02")
        assert record.net_edge_per_contract is not None
        assert record.net_edge_per_contract < 0
        assert record.fee_per_contract is not None
        assert record.fee_per_contract > d("0.02")

    def test_records_an_acceptance_with_size_and_profit(self) -> None:
        _, actions = feed_both()
        record = only_record(actions)
        assert record.accepted is True
        assert record.reason is None
        assert record.contracts == 100
        assert record.total_net_profit == d("2.0825")

    def test_records_an_empty_book(self) -> None:
        state = initial_state(pairs=[PAIR])
        state, _ = step(
            state, BookUpdate(at_ms=1_000, book=book(Venue.KALSHI, PAIR.kalshi_market_id))
        )
        _, actions = step(
            state,
            BookUpdate(
                at_ms=1_000, book=empty_book(Venue.POLYMARKET, PAIR.polymarket_market_id)
            ),
        )
        assert only_record(actions).reason is RejectReason.EMPTY_BOOK


class TestFreshnessGate:
    def test_rejects_when_a_book_is_older_than_the_age_limit(self) -> None:
        _, actions = feed_both(kalshi_received=1_000, poly_received=1_000, now_ms=9_000)
        assert only_record(actions).reason is RejectReason.STALE_BOOK

    def test_rejects_when_the_two_venues_disagree_on_freshness(self) -> None:
        """Both books are recent enough individually; only the gap is the problem."""
        _, actions = feed_both(kalshi_received=1_000, poly_received=1_900, now_ms=1_900)
        assert only_record(actions).reason is RejectReason.EXCESSIVE_SKEW

    def test_accepts_when_both_books_are_fresh_and_aligned(self) -> None:
        _, actions = feed_both(kalshi_received=1_000, poly_received=1_050, now_ms=1_050)
        assert only_record(actions).accepted is True

    def test_records_the_measured_skew_on_every_evaluation(self) -> None:
        _, actions = feed_both(kalshi_received=1_000, poly_received=1_050, now_ms=1_050)
        assert only_record(actions).skew_ms == 50

    def test_a_freshness_rejection_still_carries_the_economics(self) -> None:
        """Otherwise the corpus cannot answer what a looser gate would have
        found, and the gate thresholds are explicitly still an open decision."""
        _, actions = feed_both(kalshi_received=1_000, poly_received=1_000, now_ms=9_000)
        record = only_record(actions)
        assert record.reason is RejectReason.STALE_BOOK
        assert record.gross_edge == d("0.05")
        assert record.net_edge_per_contract is not None
        assert record.net_edge_per_contract > 0
        assert record.contracts == 0, "a rejected candidate trades nothing"

    def test_records_venue_skew_separately_from_receipt_skew(self) -> None:
        """Two books can arrive together yet describe moments 400ms apart.
        Receipt time cannot see that, so venue time is recorded alongside."""
        state = initial_state(pairs=[PAIR])
        state, _ = step(
            state,
            BookUpdate(
                at_ms=1_000,
                book=book(
                    Venue.KALSHI,
                    PAIR.kalshi_market_id,
                    "0.40",
                    100,
                    received_ts_ms=1_000,
                    venue_ts_ms=600,
                ),
            ),
        )
        _, actions = step(
            state,
            BookUpdate(
                at_ms=1_000,
                book=book(
                    Venue.POLYMARKET,
                    PAIR.polymarket_market_id,
                    "0.55",
                    100,
                    received_ts_ms=1_000,
                    venue_ts_ms=1_000,
                ),
            ),
        )
        record = only_record(actions)
        assert record.skew_ms == 0
        assert record.venue_skew_ms == 400

    def test_a_stricter_skew_threshold_rejects_what_the_default_accepts(self) -> None:
        _, lenient = feed_both(kalshi_received=1_000, poly_received=1_050, now_ms=1_050)
        _, strict = feed_both(
            kalshi_received=1_000,
            poly_received=1_050,
            now_ms=1_050,
            config=Config(max_skew_ms=10, max_age_ms=5_000),
        )
        assert only_record(lenient).accepted is True
        assert only_record(strict).reason is RejectReason.EXCESSIVE_SKEW


class TestDeterminism:
    def test_the_same_events_produce_the_same_records(self) -> None:
        first_state, first_actions = feed_both()
        second_state, second_actions = feed_both()
        assert list(first_actions) == list(second_actions)
        assert first_state.books == second_state.books
