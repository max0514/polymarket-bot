"""Shared test builders.

Books default to ``venue_ts_ms == received_ts_ms`` — no transport lag — so that
a test which cares about venue-time skew has to say so explicitly.
"""

from decimal import Decimal

from arb.book import Book, Level, Venue


def d(value: str) -> Decimal:
    return Decimal(value)


def level(price: str, size: int) -> Level:
    return Level(price=d(price), size=size)


def book(
    venue: Venue,
    market_id: str,
    ask_price: str = "0.40",
    ask_size: int = 100,
    received_ts_ms: int = 1_000,
    venue_ts_ms: int | None = None,
) -> Book:
    return Book(
        venue=venue,
        market_id=market_id,
        asks=(level(ask_price, ask_size),),
        bids=(),
        venue_ts_ms=received_ts_ms if venue_ts_ms is None else venue_ts_ms,
        received_ts_ms=received_ts_ms,
    )


def empty_book(venue: Venue, market_id: str, received_ts_ms: int = 1_000) -> Book:
    return Book(
        venue=venue,
        market_id=market_id,
        asks=(),
        bids=(),
        venue_ts_ms=received_ts_ms,
        received_ts_ms=received_ts_ms,
    )
