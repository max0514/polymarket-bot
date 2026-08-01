"""Sizing tests.

The property that matters most here is *marginal*, not average. The previous
implementation walked the book on gross edge and applied fees afterward as a
proportional haircut, which meant it kept taking contracts that lost money as
long as earlier ones subsidised them — and could never reject a trade at all,
because scaling a non-negative number cannot make it negative.
"""

from decimal import Decimal

from arb.fees import Category
from arb.sizing import walk_pair
from helpers import d, level

SPORTS = Category.SPORTS


class TestWalkPair:
    def test_no_levels_means_no_position(self) -> None:
        result = walk_pair([], [], SPORTS)
        assert result.contracts == 0
        assert result.total_net_profit == d("0")
        assert result.fills == ()

    def test_takes_a_clearly_profitable_pair(self) -> None:
        # 1 - 0.40 - 0.55 = 0.05 gross; fees 0.029175; net 0.020825/contract.
        result = walk_pair([level("0.40", 100)], [level("0.55", 100)], SPORTS)
        assert result.contracts == 100
        assert result.total_net_profit == d("2.0825")

    def test_rejects_a_pair_that_is_gross_positive_but_net_negative(self) -> None:
        """The property the old implementation structurally could not have.

        Gross edge is +0.02, so a gross walk would take it. Fees are 0.029972,
        so the trade loses money.
        """
        result = walk_pair([level("0.48", 100)], [level("0.50", 100)], SPORTS)
        assert result.contracts == 0
        assert result.total_net_profit == d("0")

    def test_stops_at_the_first_unprofitable_level_not_the_average(self) -> None:
        """Level 1 nets +0.020825; level 2 is gross-positive but nets -0.019623.

        Averaging across both would still show a profit, so a walk that stops on
        aggregate profitability would take all 200. It must take only 100.
        """
        result = walk_pair(
            [level("0.40", 100), level("0.44", 100)],
            [level("0.55", 200)],
            SPORTS,
        )
        assert result.contracts == 100
        assert len(result.fills) == 1

    def test_size_is_capped_by_the_thinner_side(self) -> None:
        result = walk_pair([level("0.40", 50)], [level("0.55", 200)], SPORTS)
        assert result.contracts == 50

    def test_consumes_multiple_levels_while_each_stays_profitable(self) -> None:
        result = walk_pair(
            [level("0.40", 50), level("0.41", 50)],
            [level("0.55", 100)],
            SPORTS,
        )
        assert result.contracts == 100
        assert len(result.fills) == 2

    def test_respects_an_explicit_contract_cap(self) -> None:
        result = walk_pair(
            [level("0.40", 500)], [level("0.55", 500)], SPORTS, max_contracts=75
        )
        assert result.contracts == 75

    def test_a_zero_cap_takes_nothing(self) -> None:
        result = walk_pair(
            [level("0.40", 500)], [level("0.55", 500)], SPORTS, max_contracts=0
        )
        assert result.contracts == 0

    def test_min_net_edge_raises_the_bar(self) -> None:
        asks_k = [level("0.40", 100)]
        asks_p = [level("0.55", 100)]
        assert walk_pair(asks_k, asks_p, SPORTS, min_net_edge=d("0.02")).contracts == 100
        assert walk_pair(asks_k, asks_p, SPORTS, min_net_edge=d("0.03")).contracts == 0

    def test_total_profit_is_the_sum_over_fills(self) -> None:
        result = walk_pair(
            [level("0.40", 50), level("0.41", 50)],
            [level("0.55", 100)],
            SPORTS,
        )
        expected = sum(
            (fill.net_edge_per_contract * fill.contracts for fill in result.fills),
            start=Decimal(0),
        )
        assert result.total_net_profit == expected

    def test_exhausting_one_side_ends_the_walk(self) -> None:
        result = walk_pair(
            [level("0.40", 100)],
            [level("0.55", 100), level("0.55", 100)],
            SPORTS,
        )
        assert result.contracts == 100

    def test_a_contract_at_exactly_zero_net_edge_is_not_taken(self) -> None:
        """Zero edge is not free: it consumes balance at both venues and adds
        settlement risk, for no return. Priced so net edge lands exactly on
        zero — 0.0175 gross against a 0.0175 Kalshi fee, Polymarket free."""
        result = walk_pair(
            [level("0.50", 100)], [level("0.4825", 100)], Category.GEOPOLITICS
        )
        assert result.contracts == 0

    def test_a_contract_just_above_zero_net_edge_is_taken(self) -> None:
        result = walk_pair(
            [level("0.50", 100)], [level("0.4820", 100)], Category.GEOPOLITICS
        )
        assert result.contracts == 100

    def test_category_changes_the_hurdle(self) -> None:
        """Geopolitics is free on Polymarket, so a pair too thin for sports clears."""
        asks_k = [level("0.47", 100)]
        asks_p = [level("0.51", 100)]
        assert walk_pair(asks_k, asks_p, SPORTS).contracts == 0
        assert walk_pair(asks_k, asks_p, Category.GEOPOLITICS).contracts == 100
