"""Seam 2 - deterministic pair verification.

`verify(kalshi_series, polymarket_market) -> Verdict`. Pure: no I/O, no clock,
no model. The proposing model has no authority here; this layer either finds
mechanical identity in the two contracts' terms or it rejects.

Two properties do the real work:

* **Fails closed.** A term that is not stated on both sides is not "probably
  the same", it is unverifiable, and unverifiable rejects. Silence is not
  agreement.
* **Any divergence rejects outright.** No severity judgement, because severity
  judgements get made under time pressure and get made wrong.
* **Inapplicability is category-specific.** A term a category's markets cannot
  state - a numeric threshold on a game-winner market - would reject every
  pair in the category if it were required, so `CATEGORY_OPTIONAL_FIELDS`
  names those terms per category. Mutual silence there is agreement by
  inapplicability; one-sided silence still rejects.

Comparison is exact after conservative normalisation. Case and surrounding
whitespace are presentation; anything beyond that is a difference in terms, and
resolving whether two differently-worded rules mean the same thing is inference,
which is what this layer exists to avoid.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from arb.contract_terms import (
    COMPARED_TERM_SPECS,
    OPTIONAL_FIELDS,
    ContractTerms,
    optional_fields,
)

__all__ = [
    "ContractTerms",
    "Failure",
    "KalshiSeries",
    "PolymarketMarket",
    "OPTIONAL_FIELDS",
    "Verdict",
    "normalise_term",
    "optional_fields",
    "verify",
]


class Failure(Enum):
    """Why a proposed pair was not verified."""

    UNVERIFIABLE_SETTLEMENT_SOURCE = "unverifiable_settlement_source"
    UNVERIFIABLE_SETTLING_RELEASE = "unverifiable_settling_release"
    UNVERIFIABLE_VOID_RULE = "unverifiable_void_rule"
    UNVERIFIABLE_POSTPONEMENT_RULE = "unverifiable_postponement_rule"
    UNVERIFIABLE_OVERTIME_RULE = "unverifiable_overtime_rule"
    UNVERIFIABLE_THRESHOLD = "unverifiable_threshold"
    UNVERIFIABLE_TIE_BREAK_RULE = "unverifiable_tie_break_rule"

    DIVERGENT_SETTLEMENT_SOURCE = "divergent_settlement_source"
    DIVERGENT_SETTLING_RELEASE = "divergent_settling_release"
    DIVERGENT_VOID_RULE = "divergent_void_rule"
    DIVERGENT_POSTPONEMENT_RULE = "divergent_postponement_rule"
    DIVERGENT_OVERTIME_RULE = "divergent_overtime_rule"
    DIVERGENT_THRESHOLD = "divergent_threshold"
    DIVERGENT_TIE_BREAK_RULE = "divergent_tie_break_rule"

    #: The two sides disagree about whether the settling source publishes
    #: revisions at all.
    DIVERGENT_REVISABILITY = "divergent_revisability"
    #: A revisable source with no pinned release timestamp: a later revision
    #: could split a pair that agreed at publication.
    RELEASE_NOT_PINNED = "release_not_pinned"
    DIVERGENT_RELEASE_TIMESTAMP = "divergent_release_timestamp"


@dataclass(frozen=True, slots=True)
class KalshiSeries:
    """A Kalshi contract family, carrying structured settlement sources and a
    contract-terms document."""

    series_ticker: str
    title: str
    contract_terms_url: str
    terms: ContractTerms
    #: The venue's resolution language, verbatim. Never machine-compared - the
    #: structured fields in `terms` are the comparison - but shown to the
    #: reviewer, whose job is to catch what the extraction missed.
    resolution_text: str = ""
    #: The tradeable event page - where the market itself is listed, as opposed
    #: to the terms document behind it.
    event_url: str = ""


@dataclass(frozen=True, slots=True)
class PolymarketMarket:
    condition_id: str
    question: str
    resolution_source_url: str
    terms: ContractTerms
    #: See `KalshiSeries.resolution_text`.
    resolution_text: str = ""
    #: See `KalshiSeries.event_url`.
    event_url: str = ""


@dataclass(frozen=True, slots=True)
class Verdict:
    verified: bool
    failures: tuple[Failure, ...]

    def as_record(self) -> dict[str, str]:
        return {
            "verified": "1" if self.verified else "0",
            "failures": ",".join(failure.value for failure in self.failures),
        }


def verify(
    kalshi: KalshiSeries,
    polymarket: PolymarketMarket,
    *,
    category: str = "",
) -> Verdict:
    """Compare two contracts' terms and report every reason they do not match.

    Every failure is collected rather than short-circuiting on the first, so a
    reviewer sees the whole diff in one pass instead of one per review cycle.

    `category` selects which terms the category's markets are incapable of
    stating, and so where mutual silence is agreement by inapplicability
    rather than a fact nobody checked. Omitting it gets the strictest set.
    """
    failures: list[Failure] = []
    optional = optional_fields(category)

    for spec in COMPARED_TERM_SPECS:
        if spec.unverifiable_failure is None or spec.divergent_failure is None:
            raise AssertionError("directly compared terms require both failures")
        unverifiable = Failure(spec.unverifiable_failure)
        divergent = Failure(spec.divergent_failure)
        left = normalise_term(getattr(kalshi.terms, spec.name))
        right = normalise_term(getattr(polymarket.terms, spec.name))
        if left is None and right is None:
            if spec.name not in optional:
                failures.append(unverifiable)
        elif left is None or right is None:
            failures.append(unverifiable)
        elif left != right:
            failures.append(divergent)

    failures.extend(_release_failures(kalshi.terms, polymarket.terms))

    # Ordered by the enum's own declaration order so that the same verdict
    # always serialises identically, whatever order the checks ran in.
    ordered = tuple(sorted(set(failures), key=list(Failure).index))
    return Verdict(verified=not ordered, failures=ordered)


def _release_failures(
    kalshi: ContractTerms, polymarket: ContractTerms
) -> list[Failure]:
    """Revision handling.

    A source that publishes revisions can retroactively disagree with itself,
    which splits a pair that agreed at publication. Such a pair is verifiable
    only when both venues pin the same release timestamp.
    """
    if kalshi.revisable != polymarket.revisable:
        return [Failure.DIVERGENT_REVISABILITY]
    if not kalshi.revisable:
        return []

    left = normalise_term(kalshi.settling_release_timestamp)
    right = normalise_term(polymarket.settling_release_timestamp)
    if left is None or right is None:
        return [Failure.RELEASE_NOT_PINNED]
    if left != right:
        return [Failure.DIVERGENT_RELEASE_TIMESTAMP]
    return []


def normalise_term(value: str | None) -> str | None:
    """Normalise a term for comparison, or `None` if the venue did not state it.

    Whitespace-only is treated as unstated: an empty field in a contract-terms
    document says nothing, and treating it as a value that happens to match
    another empty field would let two silences verify as agreement.
    """
    if value is None:
        return None
    normalised = " ".join(value.split()).casefold()
    return normalised or None
