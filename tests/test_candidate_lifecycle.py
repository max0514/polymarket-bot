"""The Candidate lifecycle through both persistence adapters."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from arb.registry import PairCandidate, PairStatus
from arb.shell.candidate_lifecycle import (
    CandidateLifecycle,
    InMemoryCandidateStore,
)
from arb.shell.candidates import CandidateStore
from tests.test_registry import proposed
from tests.test_verification import market


def lifecycle(
    *candidates: PairCandidate,
) -> tuple[CandidateLifecycle, InMemoryCandidateStore]:
    store = InMemoryCandidateStore(candidates)
    return CandidateLifecycle(store, lambda: 2_000), store


class TestInMemoryAdapter:
    def test_proposal_is_verified_and_added_once(self) -> None:
        candidates, store = lifecycle()

        assert candidates.propose(proposed()) is True
        assert candidates.propose(proposed()) is False
        candidate = store.get("nfl-kc")
        assert candidate is not None
        assert candidate.status is PairStatus.AWAITING_APPROVAL

    def test_override_is_reverified_and_audited(self) -> None:
        rejected = replace(
            proposed(), polymarket=market(void_rule="Void never")
        )
        candidates, store = lifecycle(rejected)

        candidates.approve("nfl-kc", operator="max")

        approved = store.get("nfl-kc")
        assert approved is not None
        assert approved.status is PairStatus.APPROVED
        assert "divergent_void_rule" in approved.operator_note

    def test_stale_transition_is_refused(self) -> None:
        candidates, _ = lifecycle()
        candidates.propose(proposed())
        candidates.approve("nfl-kc", operator="max")

        with pytest.raises(ValueError, match="changed to approved"):
            candidates.approve("nfl-kc", operator="max")


class TestSqliteAdapter:
    def test_ground_truth_is_durable(self, tmp_path: Path) -> None:
        store = CandidateStore(tmp_path / "pairs.sqlite")
        candidates = CandidateLifecycle(store, lambda: 2_000)
        candidates.propose(proposed())
        candidates.approve("nfl-kc", operator="max")

        candidates.record_ground_truth(
            "nfl-kc", settled_identically=False
        )

        reopened = CandidateStore(tmp_path / "pairs.sqlite").get("nfl-kc")
        assert reopened is not None
        assert reopened.settled_identically is False
        assert reopened.verdict is not None
        assert reopened.verdict.verified is True
