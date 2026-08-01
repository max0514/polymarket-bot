"""The decision core.

`step` is the system's only seam. It is pure: no clock, no sockets, no
database. Time arrives inside events, so replaying a recorded log reproduces a
run exactly — which is what lets the same artefact serve as the regression
suite, the backtest, and the instrument the verdict is computed from.

The shell around it owns venue clients, tunnels, persistence, and scheduling. It
translates the world into events and carries out actions, and contains no
decisions of its own.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from arb.actions import Action, EmitDecisionRecord
from arb.book import Book, Venue
from arb.events import BookUpdate, Event
from arb.fees import Category, pair_fee_per_contract
from arb.records import DecisionRecord, RejectReason
from arb.sizing import gross_edge, net_edge_per_contract, walk_pair

ZERO = Decimal(0)

BookKey = tuple[Venue, str]


@dataclass(frozen=True)
class MatchedPair:
    """Two contracts verified to settle identically.

    Membership here means the pair has already cleared rule verification and
    operator approval. The reducer treats the registry as given and never
    decides what belongs in it.
    """

    pair_id: str
    kalshi_market_id: str
    polymarket_market_id: str
    category: Category

    def covers(self, key: BookKey) -> bool:
        """Whether a book identifies one of this pair's two legs."""
        venue, market_id = key
        return self.market_id_for(venue) == market_id

    def market_id_for(self, venue: Venue) -> str:
        if venue is Venue.KALSHI:
            return self.kalshi_market_id
        return self.polymarket_market_id


@dataclass(frozen=True)
class Config:
    """Operator-set thresholds.

    ``max_age_ms`` bounds how stale either book may be. ``max_skew_ms`` bounds
    how far apart in time the two may be *from each other* — the tighter and
    more important of the two, because a gap between venues can invent a spread
    that never existed at any single instant.
    """

    max_skew_ms: int = 500
    max_age_ms: int = 2_000
    min_net_edge: Decimal = ZERO
    max_contracts: int | None = None


@dataclass(frozen=True)
class State:
    pairs: tuple[MatchedPair, ...]
    books: Mapping[BookKey, Book]
    config: Config


def initial_state(
    pairs: Iterable[MatchedPair] = (),
    config: Config | None = None,
) -> State:
    return State(pairs=tuple(pairs), books={}, config=config or Config())


def step(state: State, event: Event) -> tuple[State, Sequence[Action]]:
    """Apply one event, returning the next state and the actions it implies."""
    if isinstance(event, BookUpdate):
        return _on_book_update(state, event)
    raise AssertionError(f"unhandled event type: {type(event).__name__}")


def _on_book_update(state: State, event: BookUpdate) -> tuple[State, Sequence[Action]]:
    key: BookKey = (event.book.venue, event.book.market_id)
    books = dict(state.books)
    books[key] = event.book
    updated = replace(state, books=books)

    actions: tuple[Action, ...] = tuple(
        EmitDecisionRecord(_evaluate(updated, pair, event.at_ms))
        for pair in updated.pairs
        if pair.covers(key)
    )
    return updated, actions


def _evaluate(state: State, pair: MatchedPair, now_ms: int) -> DecisionRecord:
    """Evaluate one pair against the current books.

    Always returns a record. A rejection carries as much of the economics as was
    computed before the rejecting condition was hit, so the corpus can be
    re-analysed later under different thresholds without recollecting data.
    """
    config = state.config
    kalshi = state.books.get((Venue.KALSHI, pair.kalshi_market_id))
    polymarket = state.books.get((Venue.POLYMARKET, pair.polymarket_market_id))

    if kalshi is None or polymarket is None:
        return DecisionRecord(
            pair_id=pair.pair_id,
            evaluated_at_ms=now_ms,
            accepted=False,
            reason=RejectReason.MISSING_BOOK,
            category=pair.category,
        )

    kalshi_age = kalshi.age_ms(now_ms)
    polymarket_age = polymarket.age_ms(now_ms)
    skew_ms = abs(kalshi_age - polymarket_age)
    venue_skew_ms = abs(kalshi.venue_ts_ms - polymarket.venue_ts_ms)

    reason: RejectReason | None = None
    kalshi_price: Decimal | None = None
    polymarket_price: Decimal | None = None
    gross: Decimal | None = None
    fee: Decimal | None = None
    net: Decimal | None = None
    contracts = 0
    total_net_profit = ZERO

    # Top-of-book economics are cheap and are recorded whenever both books have
    # depth — including for candidates a freshness gate is about to reject. A
    # rejection that records what the edge looked like can be re-examined under
    # a different threshold; one that records only its reason cannot, and the
    # thresholds here are explicitly still open.
    if kalshi.asks and polymarket.asks:
        kalshi_price = kalshi.asks[0].price
        polymarket_price = polymarket.asks[0].price
        gross = gross_edge(kalshi_price, polymarket_price)
        fee = pair_fee_per_contract(kalshi_price, polymarket_price, pair.category)
        net = net_edge_per_contract(kalshi_price, polymarket_price, pair.category)

    if kalshi_price is None or polymarket_price is None:
        reason = RejectReason.EMPTY_BOOK
    elif max(kalshi_age, polymarket_age) > config.max_age_ms:
        reason = RejectReason.STALE_BOOK
    elif skew_ms > config.max_skew_ms:
        reason = RejectReason.EXCESSIVE_SKEW
    else:
        # The book walk is the expensive part, so it runs only once the gates
        # have passed. Size and profit describe what was decided, not what was
        # merely observed, so a rejected candidate carries zero of both.
        sizing = walk_pair(
            kalshi.asks,
            polymarket.asks,
            pair.category,
            min_net_edge=config.min_net_edge,
            max_contracts=config.max_contracts,
        )
        if sizing.contracts == 0:
            reason = RejectReason.NO_PROFITABLE_SIZE
        else:
            contracts = sizing.contracts
            total_net_profit = sizing.total_net_profit

    return DecisionRecord(
        pair_id=pair.pair_id,
        evaluated_at_ms=now_ms,
        accepted=reason is None,
        reason=reason,
        category=pair.category,
        kalshi_price=kalshi_price,
        polymarket_price=polymarket_price,
        gross_edge=gross,
        fee_per_contract=fee,
        net_edge_per_contract=net,
        contracts=contracts,
        total_net_profit=total_net_profit,
        kalshi_age_ms=kalshi_age,
        polymarket_age_ms=polymarket_age,
        skew_ms=skew_ms,
        venue_skew_ms=venue_skew_ms,
    )
