"""Fee-aware position sizing.

Sizing walks both ask ladders together and stops at the first contract whose
*marginal* net edge is unprofitable. That distinction is the whole point: a walk
that stops on aggregate profitability keeps buying loss-making contracts as long
as the top of the book subsidises them, which both overstates size and flatters
the result.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from arb.book import Level
from arb.fees import Category, pair_fee_per_contract

ZERO = Decimal(0)
ONE = Decimal(1)


def gross_edge(kalshi_price: Decimal, polymarket_price: Decimal) -> Decimal:
    """What is left of the dollar after buying both legs, before fees.

    Both legs are bought, and exactly one of them pays out $1 at settlement, so
    anything under a combined $1.00 is the raw spread.
    """
    return ONE - kalshi_price - polymarket_price


def net_edge_per_contract(
    kalshi_price: Decimal,
    polymarket_price: Decimal,
    category: Category,
) -> Decimal:
    """Gross edge less the real, price-dependent cost of both legs."""
    return gross_edge(kalshi_price, polymarket_price) - pair_fee_per_contract(
        kalshi_price, polymarket_price, category
    )


@dataclass(frozen=True)
class Fill:
    """A contiguous run of contracts taken at one price on each side."""

    kalshi_price: Decimal
    polymarket_price: Decimal
    contracts: int
    net_edge_per_contract: Decimal


@dataclass(frozen=True)
class Sizing:
    contracts: int
    total_net_profit: Decimal
    fills: tuple[Fill, ...]


def walk_pair(
    kalshi_asks: Sequence[Level],
    polymarket_asks: Sequence[Level],
    category: Category,
    min_net_edge: Decimal = ZERO,
    max_contracts: int | None = None,
) -> Sizing:
    """Size a hold-to-settlement pair against both books.

    Returns zero contracts when nothing clears the hurdle — including when gross
    edge is positive but fees exceed it, which is the case the previous
    implementation could not represent.

    ``max_contracts`` is the caller's cap from balance floors and concentration
    budgets; sizing does not know where it came from.
    """
    if max_contracts is not None and max_contracts < 0:
        raise ValueError(f"max_contracts {max_contracts} is negative")

    fills: list[Fill] = []
    total_profit = ZERO
    taken = 0

    i = j = 0
    kalshi_left = kalshi_asks[0].size if kalshi_asks else 0
    poly_left = polymarket_asks[0].size if polymarket_asks else 0

    while i < len(kalshi_asks) and j < len(polymarket_asks):
        if kalshi_left == 0:
            i += 1
            if i < len(kalshi_asks):
                kalshi_left = kalshi_asks[i].size
            continue
        if poly_left == 0:
            j += 1
            if j < len(polymarket_asks):
                poly_left = polymarket_asks[j].size
            continue

        kalshi_price = kalshi_asks[i].price
        poly_price = polymarket_asks[j].price
        edge = net_edge_per_contract(kalshi_price, poly_price, category)
        # Strictly positive, and at or above the operator's floor. A contract at
        # exactly zero edge is free to hold but not free to carry: it consumes
        # balance at both venues and adds settlement risk for no return.
        if edge <= ZERO or edge < min_net_edge:
            break

        take = min(kalshi_left, poly_left)
        if max_contracts is not None:
            take = min(take, max_contracts - taken)
        if take <= 0:
            break

        fills.append(
            Fill(
                kalshi_price=kalshi_price,
                polymarket_price=poly_price,
                contracts=take,
                net_edge_per_contract=edge,
            )
        )
        total_profit += edge * take
        taken += take
        kalshi_left -= take
        poly_left -= take

    return Sizing(contracts=taken, total_net_profit=total_profit, fills=tuple(fills))
