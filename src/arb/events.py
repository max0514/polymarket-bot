"""Inbound events.

Everything the outside world does to the system arrives here, including the
passage of time: each event carries ``at_ms`` rather than letting the reducer
read a clock. That is what makes a recorded event log replay to an identical
result, which in turn is what lets one artefact serve as the test suite, the
backtest, and the verdict instrument.

The union grows as tickets land — order acknowledgements, fills, settlements,
dispute notifications, and connectivity changes all become events.
"""

from __future__ import annotations

from dataclasses import dataclass

from arb.book import Book


@dataclass(frozen=True)
class BookUpdate:
    """A venue published a new book for one market."""

    at_ms: int
    book: Book


Event = BookUpdate
