"""Decision Record persistence.

Part of the shell, not the core: it performs effects and the reducer does not
know it exists.

Money is stored as TEXT and read back through ``Decimal``. Storing it as REAL
would round every fee and edge to the nearest representable float, which is
tolerable for display and not tolerable for a corpus that a verdict is computed
from — the edges being measured here are single-digit cents.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from arb.actions import Action, EmitDecisionRecord
from arb.fees import Category
from arb.records import DecisionRecord, RejectReason

_SCHEMA = """
CREATE TABLE IF NOT EXISTS decision_records (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    pair_id               TEXT    NOT NULL,
    evaluated_at_ms       INTEGER NOT NULL,
    accepted              INTEGER NOT NULL,
    reason                TEXT,
    category              TEXT    NOT NULL,
    kalshi_price          TEXT,
    polymarket_price      TEXT,
    gross_edge            TEXT,
    fee_per_contract      TEXT,
    net_edge_per_contract TEXT,
    contracts             INTEGER NOT NULL,
    total_net_profit      TEXT    NOT NULL,
    kalshi_age_ms         INTEGER,
    polymarket_age_ms     INTEGER,
    skew_ms               INTEGER,
    venue_skew_ms         INTEGER
);
CREATE INDEX IF NOT EXISTS idx_decision_records_pair    ON decision_records (pair_id);
CREATE INDEX IF NOT EXISTS idx_decision_records_time    ON decision_records (evaluated_at_ms);
CREATE INDEX IF NOT EXISTS idx_decision_records_reason  ON decision_records (reason);
"""

#: Column order, used to build both the insert and the row decoder. Adding a
#: field means touching this tuple, the schema, the insert values, and the
#: decoder — keeping the list in one place at least stops the placeholder count
#: from drifting out of step silently.
_COLUMN_NAMES = (
    "pair_id",
    "evaluated_at_ms",
    "accepted",
    "reason",
    "category",
    "kalshi_price",
    "polymarket_price",
    "gross_edge",
    "fee_per_contract",
    "net_edge_per_contract",
    "contracts",
    "total_net_profit",
    "kalshi_age_ms",
    "polymarket_age_ms",
    "skew_ms",
    "venue_skew_ms",
)
_COLUMNS = ", ".join(_COLUMN_NAMES)
_PLACEHOLDERS = ", ".join("?" * len(_COLUMN_NAMES))


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _decimal(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


class DecisionStore:
    """Append-only store of every evaluation the system has performed."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self.ensure_schema()

    @classmethod
    def open(cls, path: Path) -> DecisionStore:
        path.parent.mkdir(parents=True, exist_ok=True)
        return cls(sqlite3.connect(path))

    @classmethod
    def in_memory(cls) -> DecisionStore:
        return cls(sqlite3.connect(":memory:"))

    def ensure_schema(self) -> None:
        """Idempotent, so reopening an existing store is safe."""
        self._connection.executescript(_SCHEMA)
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()

    def record(self, record: DecisionRecord) -> None:
        self._connection.execute(
            f"INSERT INTO decision_records ({_COLUMNS}) VALUES ({_PLACEHOLDERS})",
            (
                record.pair_id,
                record.evaluated_at_ms,
                int(record.accepted),
                record.reason.value if record.reason else None,
                record.category.value,
                _text(record.kalshi_price),
                _text(record.polymarket_price),
                _text(record.gross_edge),
                _text(record.fee_per_contract),
                _text(record.net_edge_per_contract),
                record.contracts,
                str(record.total_net_profit),
                record.kalshi_age_ms,
                record.polymarket_age_ms,
                record.skew_ms,
                record.venue_skew_ms,
            ),
        )
        self._connection.commit()

    def apply(self, actions: Iterable[Action]) -> int:
        """Persist every record-emitting action, returning how many were written.

        Actions the store has no interest in are ignored rather than rejected,
        so the shell can hand it a whole batch from the reducer.
        """
        written = 0
        for action in actions:
            if isinstance(action, EmitDecisionRecord):
                self.record(action.record)
                written += 1
        return written

    def all_records(self) -> list[DecisionRecord]:
        rows = self._connection.execute(
            f"SELECT {_COLUMNS} FROM decision_records ORDER BY id"
        ).fetchall()
        return [_row_to_record(row) for row in rows]

    def counts_by_reason(self) -> dict[str, int]:
        """The funnel: acceptances, and rejections broken down by cause.

        This is the base rate the project exists to produce — it is only
        meaningful because rejections are stored alongside acceptances.
        """
        rows = self._connection.execute(
            "SELECT CASE WHEN accepted = 1 THEN 'accepted' ELSE reason END AS bucket, "
            "COUNT(*) FROM decision_records GROUP BY bucket"
        ).fetchall()
        return {str(bucket): int(count) for bucket, count in rows}


def _row_to_record(row: Sequence[Any]) -> DecisionRecord:
    """Rebuild a record from a row. SQLite hands back untyped values, so this is
    the one place the package converts ``Any`` into the domain types."""
    return DecisionRecord(
        pair_id=str(row[0]),
        evaluated_at_ms=int(row[1]),
        accepted=bool(row[2]),
        reason=RejectReason(row[3]) if row[3] is not None else None,
        category=Category(row[4]),
        kalshi_price=_decimal(row[5]),
        polymarket_price=_decimal(row[6]),
        gross_edge=_decimal(row[7]),
        fee_per_contract=_decimal(row[8]),
        net_edge_per_contract=_decimal(row[9]),
        contracts=int(row[10]),
        total_net_profit=Decimal(row[11]),
        kalshi_age_ms=None if row[12] is None else int(row[12]),
        polymarket_age_ms=None if row[13] is None else int(row[13]),
        skew_ms=None if row[14] is None else int(row[14]),
        venue_skew_ms=None if row[15] is None else int(row[15]),
    )
