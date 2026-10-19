"""Contract Terms and the single schema that gives every term its meaning."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping

__all__ = [
    "CATEGORY_OPTIONAL_FIELDS",
    "COMPARED_TERM_SPECS",
    "ContractTerms",
    "OPTIONAL_FIELDS",
    "REVIEW_TERM_SPECS",
    "TERM_FIELDS",
    "TERM_SPECS",
    "TermSpec",
    "empty_contract_terms",
    "optional_fields",
    "terms_from_mapping",
    "terms_to_mapping",
]


@dataclass(frozen=True, slots=True)
class ContractTerms:
    """The machine-checkable settlement facts stated by one venue.

    String fields are nullable because silence is evidence: None means the
    venue did not state a fact and therefore cannot be treated as agreement.
    """

    settlement_source: str | None
    settling_release: str | None
    settling_release_timestamp: str | None
    revisable: bool
    void_rule: str | None
    postponement_rule: str | None
    overtime_rule: str | None
    threshold: str | None
    tie_break_rule: str | None


@dataclass(frozen=True, slots=True)
class TermSpec:
    """Domain meaning shared by extraction, verification, storage, and review."""

    name: str
    review_label: str

    #: Required in every category unless `CATEGORY_OPTIONAL_FIELDS`
    #: exempts it. The baseline, from which a category subtracts and
    #: to which it never adds.
    required: bool
    unverifiable_failure: str | None
    divergent_failure: str | None
    review_order: int

    @property
    def compared_directly(self) -> bool:
        return self.unverifiable_failure is not None


TERM_SPECS: tuple[TermSpec, ...] = (
    TermSpec(
        "settlement_source",
        "Settlement source",
        True,
        "unverifiable_settlement_source",
        "divergent_settlement_source",
        0,
    ),
    TermSpec(
        "settling_release",
        "Settling release",
        True,
        "unverifiable_settling_release",
        "divergent_settling_release",
        1,
    ),
    TermSpec(
        "settling_release_timestamp",
        "Release pinned to",
        False,
        None,
        None,
        7,
    ),
    TermSpec(
        "void_rule",
        "Void policy",
        True,
        "unverifiable_void_rule",
        "divergent_void_rule",
        4,
    ),
    TermSpec(
        "postponement_rule",
        "Postponement",
        True,
        "unverifiable_postponement_rule",
        "divergent_postponement_rule",
        5,
    ),
    TermSpec(
        "overtime_rule",
        "Overtime",
        False,
        "unverifiable_overtime_rule",
        "divergent_overtime_rule",
        6,
    ),
    TermSpec(
        "threshold",
        "Threshold",
        True,
        "unverifiable_threshold",
        "divergent_threshold",
        2,
    ),
    TermSpec(
        "tie_break_rule",
        "Tie-break",
        False,
        "unverifiable_tie_break_rule",
        "divergent_tie_break_rule",
        3,
    ),
)

TERM_FIELDS: tuple[str, ...] = tuple(spec.name for spec in TERM_SPECS)
COMPARED_TERM_SPECS: tuple[TermSpec, ...] = tuple(
    spec for spec in TERM_SPECS if spec.compared_directly
)
REVIEW_TERM_SPECS: tuple[TermSpec, ...] = tuple(
    sorted(COMPARED_TERM_SPECS, key=lambda spec: spec.review_order)
)
OPTIONAL_FIELDS: frozenset[str] = frozenset(
    spec.name for spec in COMPARED_TERM_SPECS if not spec.required
)

#: Terms a category's markets cannot state at all, where requiring them would
#: reject every pair in the category instead of catching anything. Sports is
#: the worked case: a game-winner market names no numeric threshold and keeps
#: no release schedule - both are economic-data facts, and a baseball game
#: states neither however well its rules are read.
#:
#: This exempts *mutual* silence only. A term one venue states and the other
#: omits stays unverifiable in every category, because that asymmetry is a
#: real difference in terms rather than an inapplicable field.
CATEGORY_OPTIONAL_FIELDS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "sports": frozenset({"settling_release", "threshold"}),
    }
)


def optional_fields(category: str = "") -> frozenset[str]:
    """The fields whose mutual silence `category` may pass the gate on.

    An unrecognised category gets the baseline, which is the strictest set: a
    category earns an exemption by being named above, never by going
    unnamed, so a caller that forgets to pass one rejects more, never less.
    """
    return OPTIONAL_FIELDS | CATEGORY_OPTIONAL_FIELDS.get(category, frozenset())


def empty_contract_terms() -> ContractTerms:
    return terms_from_mapping({})


def terms_to_mapping(terms: ContractTerms) -> dict[str, Any]:
    return {
        **{field: getattr(terms, field) for field in TERM_FIELDS},
        "revisable": terms.revisable,
    }


def terms_from_mapping(payload: Mapping[str, Any]) -> ContractTerms:
    return ContractTerms(
        revisable=bool(payload.get("revisable", False)),
        **{
            field: None if payload.get(field) is None else str(payload.get(field))
            for field in TERM_FIELDS
        },
    )
