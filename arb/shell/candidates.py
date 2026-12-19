"""Candidate persistence - the approval workflow's memory.

Unlike the Decision Record store, this one is *not* append-only: a candidate is
a thing with a lifecycle (proposed, verified, decided, eventually labelled by
settlement), and each stage overwrites the last. What must not be lost is the
history recorded *on* the row - model confidence, rule verdict, operator
decision, ground truth - because together they are the calibration dataset.

Contract terms are stored as JSON rather than flattened into columns. Every
term is nullable, and `NULL` has to survive the round trip distinctly from the
empty string: that difference is exactly "the venue did not state this" versus
"the venue stated nothing", which is the difference between unverifiable and
matched.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Collection
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator, Mapping

from arb.contract_terms import (
    ContractTerms,
    terms_from_mapping,
    terms_to_mapping,
)
from arb.domain import MatchedPair
from arb.registry import PairCandidate, PairStatus, registry_from
from arb.verification import Failure, KalshiSeries, PolymarketMarket, Verdict

__all__ = ["CandidateStore"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pair_candidates (
    pair_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    settlement_date TEXT NOT NULL,
    model_confidence TEXT NOT NULL,
    proposed_at_ms INTEGER NOT NULL,
    status TEXT NOT NULL,
    rule_verified INTEGER,
    rule_failures TEXT NOT NULL DEFAULT '',
    kalshi_ticker TEXT NOT NULL,
    kalshi_title TEXT NOT NULL,
    kalshi_url TEXT NOT NULL,
    kalshi_terms TEXT NOT NULL,
    polymarket_id TEXT NOT NULL,
    polymarket_question TEXT NOT NULL,
    polymarket_url TEXT NOT NULL,
    polymarket_terms TEXT NOT NULL,
    kalshi_resolution_text TEXT NOT NULL DEFAULT '',
    polymarket_resolution_text TEXT NOT NULL DEFAULT '',
    kalshi_event_url TEXT NOT NULL DEFAULT '',
    polymarket_event_url TEXT NOT NULL DEFAULT '',
    operator TEXT NOT NULL DEFAULT '',
    operator_note TEXT NOT NULL DEFAULT '',
    decided_at_ms INTEGER,
    settled_identically INTEGER
);
CREATE INDEX IF NOT EXISTS idx_candidates_status ON pair_candidates(status);
"""

_COLUMNS = (
    "pair_id",
    "category",
    "settlement_date",
    "model_confidence",
    "proposed_at_ms",
    "status",
    "rule_verified",
    "rule_failures",
    "kalshi_ticker",
    "kalshi_title",
    "kalshi_url",
    "kalshi_terms",
    "polymarket_id",
    "polymarket_question",
    "polymarket_url",
    "polymarket_terms",
    "kalshi_resolution_text",
    "polymarket_resolution_text",
    "kalshi_event_url",
    "polymarket_event_url",
    "operator",
    "operator_note",
    "decided_at_ms",
    "settled_identically",
)


class CandidateStore:
    """Every proposed pair and whatever has happened to it since."""

    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            # Stores created before a column existed migrate in place, so an
            # operator's decided pairs survive an upgrade.
            for column in (
                "kalshi_resolution_text",
                "polymarket_resolution_text",
                "kalshi_event_url",
                "polymarket_event_url",
            ):
                _ensure_column(conn, column)
            _ensure_column(conn, "rule_verified", "INTEGER")
            _ensure_column(
                conn, "rule_failures", "TEXT NOT NULL DEFAULT ''"
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def save(self, candidate: PairCandidate) -> None:
        """Insert or replace. A candidate has one row for its whole life."""
        with self._connect() as conn:
            _insert(conn, candidate, "OR REPLACE")

    def add(self, candidate: PairCandidate) -> bool:
        """Insert once so re-proposal cannot overwrite a decision."""
        with self._connect() as conn:
            cursor = _insert(conn, candidate, "OR IGNORE")
            return cursor.rowcount == 1

    def change(
        self,
        pair_id: str,
        expected: Collection[PairStatus],
        transform: Callable[[PairCandidate], PairCandidate],
    ) -> PairCandidate:
        """Apply one status-aware transition and reject stale callers."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM pair_candidates WHERE pair_id = ?", (pair_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown candidate {pair_id}")
            current = _from_row(row)
            if current.status not in expected:
                choices = ", ".join(
                    sorted(status.value for status in expected)
                )
                raise ValueError(
                    f"candidate {pair_id} changed to {current.status.value}; "
                    f"expected one of {choices}"
                )
            changed = transform(current)
            assignments = ", ".join(
                f"{column} = ?" for column in _COLUMNS[1:]
            )
            cursor = conn.execute(
                f"UPDATE pair_candidates SET {assignments} "
                "WHERE pair_id = ? AND status = ?",
                (
                    *_candidate_values(changed)[1:],
                    pair_id,
                    current.status.value,
                ),
            )
            if cursor.rowcount != 1:
                raise ValueError(f"candidate {pair_id} changed concurrently")
        return changed

    def get(self, pair_id: str) -> PairCandidate | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pair_candidates WHERE pair_id = ?", (pair_id,)
            ).fetchone()
        return _from_row(row) if row is not None else None

    def all(self) -> list[PairCandidate]:
        """Every candidate, ordered by id so the review queue is stable."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM pair_candidates ORDER BY pair_id"
            ).fetchall()
        return [_from_row(row) for row in rows]

    def registry(self) -> Mapping[str, MatchedPair]:
        """The Pair Registry the reducer reads: approved candidates only."""
        return registry_from(self.all())


def _terms_to_json(terms: ContractTerms) -> str:
    return json.dumps(terms_to_mapping(terms), sort_keys=True)


def _terms_from_json(raw: str) -> ContractTerms:
    payload: dict[str, Any] = json.loads(raw)
    return terms_from_mapping(payload)


def _insert(
    conn: sqlite3.Connection, candidate: PairCandidate, conflict: str
) -> sqlite3.Cursor:
    columns = ", ".join(_COLUMNS)
    placeholders = ", ".join("?" for _ in _COLUMNS)
    return conn.execute(
        f"INSERT {conflict} INTO pair_candidates ({columns}) "
        f"VALUES ({placeholders})",
        _candidate_values(candidate),
    )


def _candidate_values(candidate: PairCandidate) -> tuple[Any, ...]:
    return (
        candidate.pair_id,
        candidate.category,
        candidate.settlement_date,
        str(candidate.model_confidence),
        candidate.proposed_at_ms,
        candidate.status.value,
        _verdict_flag(candidate.verdict),
        _verdict_failures(candidate.verdict),
        candidate.kalshi.series_ticker,
        candidate.kalshi.title,
        candidate.kalshi.contract_terms_url,
        _terms_to_json(candidate.kalshi.terms),
        candidate.polymarket.condition_id,
        candidate.polymarket.question,
        candidate.polymarket.resolution_source_url,
        _terms_to_json(candidate.polymarket.terms),
        candidate.kalshi.resolution_text,
        candidate.polymarket.resolution_text,
        candidate.kalshi.event_url,
        candidate.polymarket.event_url,
        candidate.operator,
        candidate.operator_note,
        candidate.decided_at_ms,
        _flag(candidate.settled_identically),
    )


def _from_row(row: sqlite3.Row) -> PairCandidate:
    return PairCandidate(
        pair_id=row["pair_id"],
        kalshi=KalshiSeries(
            series_ticker=row["kalshi_ticker"],
            title=row["kalshi_title"],
            contract_terms_url=row["kalshi_url"],
            terms=_terms_from_json(row["kalshi_terms"]),
            resolution_text=row["kalshi_resolution_text"],
            event_url=row["kalshi_event_url"],
        ),
        polymarket=PolymarketMarket(
            condition_id=row["polymarket_id"],
            question=row["polymarket_question"],
            resolution_source_url=row["polymarket_url"],
            terms=_terms_from_json(row["polymarket_terms"]),
            resolution_text=row["polymarket_resolution_text"],
            event_url=row["polymarket_event_url"],
        ),
        category=row["category"],
        settlement_date=row["settlement_date"],
        model_confidence=Decimal(row["model_confidence"]),
        proposed_at_ms=row["proposed_at_ms"],
        status=PairStatus(row["status"]),
        verdict=_verdict_from_row(row),
        operator=row["operator"],
        operator_note=row["operator_note"],
        decided_at_ms=row["decided_at_ms"],
        settled_identically=_unflag(row["settled_identically"]),
    )


def _ensure_column(
    conn: sqlite3.Connection,
    column: str,
    definition: str = "TEXT NOT NULL DEFAULT ''",
) -> None:
    present = {
        row["name"] for row in conn.execute("PRAGMA table_info(pair_candidates)")
    }
    if column not in present:
        conn.execute(
            f"ALTER TABLE pair_candidates ADD COLUMN {column} {definition}"
        )


def _flag(value: bool | None) -> int | None:
    return None if value is None else int(value)


def _unflag(value: int | None) -> bool | None:
    return None if value is None else bool(value)


def _verdict_flag(verdict: Verdict | None) -> int | None:
    return None if verdict is None else int(verdict.verified)


def _verdict_failures(verdict: Verdict | None) -> str:
    if verdict is None:
        return ""
    return ",".join(failure.value for failure in verdict.failures)


def _verdict_from_row(row: sqlite3.Row) -> Verdict | None:
    flag = row["rule_verified"]
    if flag is None:
        return None
    raw = str(row["rule_failures"] or "")
    failures = tuple(Failure(value) for value in raw.split(",") if value)
    return Verdict(verified=bool(flag), failures=failures)
