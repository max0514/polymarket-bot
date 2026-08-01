"""Decision store tests.

Two properties matter beyond round-tripping. Decimal money must survive storage
exactly — going through a float would quietly corrupt the corpus the verdict is
computed from. And the store must be able to report the funnel, because the
count of rejections by reason *is* the base rate the project exists to produce.
"""

from decimal import Decimal

from arb.actions import EmitDecisionRecord
from arb.fees import Category
from arb.records import DecisionRecord, RejectReason
from arb.store import DecisionStore
from helpers import d


def accepted_record(pair_id: str = "pair-1") -> DecisionRecord:
    return DecisionRecord(
        pair_id=pair_id,
        evaluated_at_ms=1_700_000_000_000,
        accepted=True,
        reason=None,
        category=Category.SPORTS,
        kalshi_price=d("0.40"),
        polymarket_price=d("0.55"),
        gross_edge=d("0.05"),
        fee_per_contract=d("0.029175"),
        net_edge_per_contract=d("0.020825"),
        contracts=100,
        total_net_profit=d("2.0825"),
        kalshi_age_ms=12,
        polymarket_age_ms=31,
        skew_ms=19,
        venue_skew_ms=7,
    )


def rejected_record(reason: RejectReason, pair_id: str = "pair-1") -> DecisionRecord:
    return DecisionRecord(
        pair_id=pair_id,
        evaluated_at_ms=1_700_000_000_000,
        accepted=False,
        reason=reason,
        category=Category.ECONOMICS,
    )


class TestRoundTrip:
    def test_an_accepted_record_survives_intact(self) -> None:
        store = DecisionStore.in_memory()
        original = accepted_record()
        store.record(original)
        assert store.all_records() == [original]

    def test_a_rejected_record_survives_with_its_reason_and_empty_economics(self) -> None:
        store = DecisionStore.in_memory()
        original = rejected_record(RejectReason.MISSING_BOOK)
        store.record(original)
        (restored,) = store.all_records()
        assert restored == original
        assert restored.reason is RejectReason.MISSING_BOOK
        assert restored.kalshi_price is None

    def test_decimal_precision_is_preserved_exactly(self) -> None:
        """Money through a float would silently corrupt the verdict corpus."""
        store = DecisionStore.in_memory()
        store.record(accepted_record())
        (restored,) = store.all_records()
        assert restored.fee_per_contract == d("0.029175")
        assert restored.total_net_profit == d("2.0825")

    def test_opening_an_existing_store_does_not_fail_or_lose_data(self) -> None:
        store = DecisionStore.in_memory()
        store.record(accepted_record())
        store.ensure_schema()
        assert len(store.all_records()) == 1


class TestApplyActions:
    def test_persists_every_emitted_record(self) -> None:
        store = DecisionStore.in_memory()
        written = store.apply(
            [
                EmitDecisionRecord(accepted_record("a")),
                EmitDecisionRecord(rejected_record(RejectReason.STALE_BOOK, "b")),
            ]
        )
        assert written == 2
        assert {r.pair_id for r in store.all_records()} == {"a", "b"}

    def test_an_empty_batch_writes_nothing(self) -> None:
        store = DecisionStore.in_memory()
        assert store.apply([]) == 0
        assert store.all_records() == []


class TestFunnel:
    def test_reports_acceptances_and_rejections_by_reason(self) -> None:
        """This breakdown is the base rate — the project's actual deliverable."""
        store = DecisionStore.in_memory()
        store.record(accepted_record("a"))
        store.record(rejected_record(RejectReason.NO_PROFITABLE_SIZE, "b"))
        store.record(rejected_record(RejectReason.NO_PROFITABLE_SIZE, "c"))
        store.record(rejected_record(RejectReason.EXCESSIVE_SKEW, "d"))

        assert store.counts_by_reason() == {
            "accepted": 1,
            "no_profitable_size": 2,
            "excessive_skew": 1,
        }

    def test_an_empty_store_reports_an_empty_funnel(self) -> None:
        assert DecisionStore.in_memory().counts_by_reason() == {}

    def test_the_denominator_counts_rejections_too(self) -> None:
        store = DecisionStore.in_memory()
        store.record(accepted_record("a"))
        for i in range(9):
            store.record(rejected_record(RejectReason.NO_PROFITABLE_SIZE, f"r{i}"))
        assert len(store.all_records()) == 10
        assert sum(store.counts_by_reason().values()) == 10
