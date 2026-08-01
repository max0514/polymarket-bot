"""Fee model tests.

The headline claim this module has to support: fees are a parabola in price,
peaking at 0.50 and collapsing in the tails. That shape is what makes the whole
strategy tails-only, so it is asserted directly rather than inferred.
"""

from decimal import Decimal

import pytest

from arb.fees import (
    Category,
    kalshi_fee_per_contract,
    kalshi_order_fee,
    pair_fee_per_contract,
    polymarket_fee_per_contract,
)
from helpers import d


class TestKalshiFee:
    def test_peaks_at_the_money(self) -> None:
        assert kalshi_fee_per_contract(d("0.50")) == d("0.0175")

    def test_is_symmetric_about_the_money(self) -> None:
        assert kalshi_fee_per_contract(d("0.20")) == kalshi_fee_per_contract(d("0.80"))

    def test_collapses_in_the_tails(self) -> None:
        assert kalshi_fee_per_contract(d("0.05")) < kalshi_fee_per_contract(d("0.20"))
        assert kalshi_fee_per_contract(d("0.20")) < kalshi_fee_per_contract(d("0.50"))

    def test_is_zero_at_the_boundaries(self) -> None:
        assert kalshi_fee_per_contract(d("0")) == d("0")
        assert kalshi_fee_per_contract(d("1")) == d("0")

    @pytest.mark.parametrize("price", ["-0.01", "1.01"])
    def test_rejects_prices_outside_the_unit_interval(self, price: str) -> None:
        with pytest.raises(ValueError):
            kalshi_fee_per_contract(d(price))


class TestKalshiOrderFee:
    def test_rounds_the_order_total_up_to_the_cent(self) -> None:
        # 0.07 * 1 * 0.5 * 0.5 = 0.0175 -> rounds up to 0.02 for a single contract.
        assert kalshi_order_fee(d("0.50"), contracts=1) == d("0.02")

    def test_rounding_is_negligible_at_size(self) -> None:
        # 0.07 * 100 * 0.5 * 0.5 = 1.75 exactly, so no rounding is applied.
        assert kalshi_order_fee(d("0.50"), contracts=100) == d("1.75")

    def test_approaches_the_smooth_rate_as_size_grows(self) -> None:
        smooth = kalshi_fee_per_contract(d("0.37")) * 10_000
        exact = kalshi_order_fee(d("0.37"), contracts=10_000)
        assert abs(exact - smooth) <= d("0.01")

    def test_zero_contracts_costs_nothing(self) -> None:
        assert kalshi_order_fee(d("0.50"), contracts=0) == d("0")


class TestPolymarketFee:
    def test_sports_at_the_money_matches_the_published_cap(self) -> None:
        # theta 0.05 -> 0.05 * 0.25 = 0.0125/share, i.e. the $1.25 per 100 cap.
        assert polymarket_fee_per_contract(d("0.50"), Category.SPORTS) == d("0.0125")

    def test_crypto_is_the_most_expensive_category(self) -> None:
        crypto = polymarket_fee_per_contract(d("0.50"), Category.CRYPTO)
        sports = polymarket_fee_per_contract(d("0.50"), Category.SPORTS)
        politics = polymarket_fee_per_contract(d("0.50"), Category.POLITICS)
        assert crypto > sports > politics

    def test_geopolitics_is_free(self) -> None:
        assert polymarket_fee_per_contract(d("0.50"), Category.GEOPOLITICS) == d("0")

    def test_never_exceeds_the_category_cap(self) -> None:
        cap = polymarket_fee_per_contract(d("0.50"), Category.SPORTS)
        for price in ("0.01", "0.25", "0.49", "0.51", "0.99"):
            assert polymarket_fee_per_contract(d(price), Category.SPORTS) <= cap


class TestPairFee:
    """The combined hurdle a gross edge has to clear.

    Because a matched pair has p1 + p2 ~= 1 and p(1-p) is symmetric about 0.50,
    both legs sit at the same p(1-p) and the total collapses to
    (0.07 + theta) * p * (1-p).
    """

    def test_sports_at_the_money_is_three_cents(self) -> None:
        fee = pair_fee_per_contract(d("0.50"), d("0.50"), Category.SPORTS)
        assert fee == d("0.03")

    @pytest.mark.parametrize(
        ("kalshi_price", "expected"),
        [
            ("0.50", "0.0300"),
            ("0.30", "0.0252"),
            ("0.20", "0.0192"),
            ("0.10", "0.0108"),
            ("0.05", "0.0057"),
        ],
    )
    def test_matches_the_published_hurdle_table(self, kalshi_price: str, expected: str) -> None:
        k = d(kalshi_price)
        fee = pair_fee_per_contract(k, Decimal(1) - k, Category.SPORTS)
        assert fee == d(expected)

    def test_is_cheaper_in_the_tails_than_at_the_money(self) -> None:
        at_money = pair_fee_per_contract(d("0.50"), d("0.50"), Category.SPORTS)
        tail = pair_fee_per_contract(d("0.05"), d("0.95"), Category.SPORTS)
        assert tail < at_money / 5
