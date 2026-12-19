"""Durable Candidate lifecycle behind one status-aware interface."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Protocol

from arb.domain import MatchedPair
from arb.registry import (
    PairCandidate,
    PairStatus,
    approve,
    record_ground_truth,
    registry_from,
    reject,
    revoke,
    verify_candidate,
)

__all__ = [
    "CandidateLifecycle",
    "CandidateRepository",
    "InMemoryCandidateStore",
]


class CandidateRepository(Protocol):
    """Persistence seam used by the Candidate lifecycle module."""

    def get(self, pair_id: str) -> PairCandidate | None: ...

    def all(self) -> list[PairCandidate]: ...

    def add(self, candidate: PairCandidate) -> bool: ...

    def change(
        self,
        pair_id: str,
        expected: Collection[PairStatus],
        transform: Callable[[PairCandidate], PairCandidate],
    ) -> PairCandidate: ...


@dataclass
class InMemoryCandidateStore:
    """In-memory adapter for tests and short-lived simulations."""

    candidates: dict[str, PairCandidate]

    def __init__(self, candidates: Collection[PairCandidate] = ()) -> None:
        self.candidates = {candidate.pair_id: candidate for candidate in candidates}

    def get(self, pair_id: str) -> PairCandidate | None:
        return self.candidates.get(pair_id)

    def all(self) -> list[PairCandidate]:
        return [self.candidates[pair_id] for pair_id in sorted(self.candidates)]

    def add(self, candidate: PairCandidate) -> bool:
        if candidate.pair_id in self.candidates:
            return False
        self.candidates[candidate.pair_id] = candidate
        return True

    def change(
        self,
        pair_id: str,
        expected: Collection[PairStatus],
        transform: Callable[[PairCandidate], PairCandidate],
    ) -> PairCandidate:
        candidate = self._required(pair_id)
        _require_status(candidate, expected)
        changed = transform(candidate)
        self.candidates[pair_id] = changed
        return changed

    def _required(self, pair_id: str) -> PairCandidate:
        candidate = self.get(pair_id)
        if candidate is None:
            raise KeyError(f"unknown candidate {pair_id}")
        return candidate


class CandidateLifecycle:
    """Candidate intents in; verified, durable lifecycle changes out."""

    _UNDECIDED = frozenset(
        {
            PairStatus.PROPOSED,
            PairStatus.AWAITING_APPROVAL,
            PairStatus.REJECTED_BY_RULES,
        }
    )
    _SWEEPABLE = frozenset(
        {PairStatus.PROPOSED, PairStatus.AWAITING_APPROVAL}
    )
    _SETTLEABLE = frozenset(
        {PairStatus.APPROVED, PairStatus.REVOKED}
    )

    def __init__(
        self, repository: CandidateRepository, clock: Callable[[], int]
    ) -> None:
        self._repository = repository
        self._clock = clock

    def get(self, pair_id: str) -> PairCandidate | None:
        return self._repository.get(pair_id)

    def all(self) -> list[PairCandidate]:
        return self._repository.all()

    def propose(self, candidate: PairCandidate) -> bool:
        """Verify and add once; an existing decision is never overwritten."""
        return self._repository.add(verify_candidate(candidate))

    def approve(self, pair_id: str, *, operator: str) -> PairCandidate:
        def transition(candidate: PairCandidate) -> PairCandidate:
            verified = verify_candidate(candidate)
            return approve(
                verified,
                operator=operator,
                at_ms=self._clock(),
                override_rules=verified.status is PairStatus.REJECTED_BY_RULES,
            )

        return self._repository.change(pair_id, self._UNDECIDED, transition)

    def reject(
        self, pair_id: str, *, operator: str, note: str = ""
    ) -> PairCandidate:
        def transition(candidate: PairCandidate) -> PairCandidate:
            return reject(
                verify_candidate(candidate),
                operator=operator,
                at_ms=self._clock(),
                note=note,
            )

        return self._repository.change(pair_id, self._SWEEPABLE, transition)

    def reject_unapproved(self, *, operator: str) -> int:
        changed = 0
        for candidate in self._repository.all():
            if candidate.status not in self._SWEEPABLE:
                continue

            def transition(current: PairCandidate) -> PairCandidate:
                verified = verify_candidate(current)
                if verified.status is PairStatus.REJECTED_BY_RULES:
                    return verified
                return reject(
                    verified,
                    operator=operator,
                    at_ms=self._clock(),
                    note="not approved",
                )

            self._repository.change(
                candidate.pair_id, self._SWEEPABLE, transition
            )
            changed += 1
        return changed

    def revoke(self, pair_id: str, *, note: str = "") -> PairCandidate:
        return self._repository.change(
            pair_id,
            {PairStatus.APPROVED},
            lambda candidate: revoke(
                candidate, at_ms=self._clock(), note=note
            ),
        )

    def record_ground_truth(
        self, pair_id: str, *, settled_identically: bool
    ) -> PairCandidate:
        return self._repository.change(
            pair_id,
            self._SETTLEABLE,
            lambda candidate: record_ground_truth(
                candidate, settled_identically=settled_identically
            ),
        )

    def registry(self) -> dict[str, MatchedPair]:
        return dict(registry_from(self._repository.all()))


def _require_status(
    candidate: PairCandidate, expected: Collection[PairStatus]
) -> None:
    if candidate.status not in expected:
        choices = ", ".join(sorted(status.value for status in expected))
        raise ValueError(
            f"candidate {candidate.pair_id} changed to "
            f"{candidate.status.value}; expected one of {choices}"
        )
