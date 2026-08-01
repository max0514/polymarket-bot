"""Venue fee models.

Both venues price taker fees on the same shape: ``p * (1 - p)``, a parabola
peaking at 0.50 and collapsing toward the boundaries. That single fact drives
the strategy, because a matched pair has ``p1 + p2 ~= 1`` and ``p * (1 - p)``
is symmetric about 0.50 — so both legs sit at nearly the same point on the
curve and the combined hurdle collapses to::

    (kalshi_rate + polymarket_theta) * p * (1 - p)

For sports and economics that is ``0.12 * p * (1 - p)``: about 3.00c at the
money and 0.57c at p=0.05. The strategy is therefore structurally viable only
in the tails.

Rates are values rather than constants because both venues have changed them
recently; Polymarket only began charging taker fees in March 2026.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal
from enum import Enum

ZERO = Decimal(0)
ONE = Decimal(1)
CENT = Decimal("0.01")

#: Kalshi's published taker multiplier, applied as ``rate * p * (1 - p)``.
KALSHI_TAKER_RATE = Decimal("0.07")


class Category(Enum):
    """Polymarket fee categories.

    Polymarket prices taker fees per category; Kalshi does not. A pair's
    category is therefore the Polymarket leg's category.
    """

    CRYPTO = "crypto"
    SPORTS = "sports"
    POLITICS = "politics"
    FINANCE = "finance"
    TECH = "tech"
    MENTIONS = "mentions"
    ECONOMICS = "economics"
    CULTURE = "culture"
    WEATHER = "weather"
    GEOPOLITICS = "geopolitics"
    OTHER = "other"


#: Polymarket taker theta by category, applied as ``theta * p * (1 - p)`` and
#: capped at its value at p=0.50 (equivalently, the published per-100-share cap).
POLYMARKET_TAKER_THETA: dict[Category, Decimal] = {
    Category.CRYPTO: Decimal("0.07"),
    Category.SPORTS: Decimal("0.05"),
    Category.POLITICS: Decimal("0.04"),
    Category.FINANCE: Decimal("0.04"),
    Category.TECH: Decimal("0.04"),
    Category.MENTIONS: Decimal("0.04"),
    Category.ECONOMICS: Decimal("0.05"),
    Category.CULTURE: Decimal("0.05"),
    Category.WEATHER: Decimal("0.05"),
    Category.GEOPOLITICS: ZERO,
    Category.OTHER: Decimal("0.05"),
}


def _require_price(price: Decimal) -> None:
    if price < ZERO or price > ONE:
        raise ValueError(f"price {price} is outside the unit interval")


def _variance(price: Decimal) -> Decimal:
    """``p * (1 - p)`` — the shape both venues charge on."""
    return price * (ONE - price)


def kalshi_fee_per_contract(price: Decimal) -> Decimal:
    """Smooth per-contract taker rate.

    Kalshi rounds an order's *total* fee up to the cent, so no exact
    per-contract figure exists. This is the underlying rate, which the marginal
    book walk needs in order to compare one contract against the next.
    Use :func:`kalshi_order_fee` for anything that has to match a statement.
    """
    _require_price(price)
    return KALSHI_TAKER_RATE * _variance(price)


def kalshi_order_fee(price: Decimal, contracts: int) -> Decimal:
    """Exact order-level taker fee, rounded up to the cent as Kalshi does.

    The rounding is material for single contracts (1.75c becomes 2c) and
    negligible at size, which is why sizing uses the smooth rate and accounting
    uses this.
    """
    _require_price(price)
    if contracts < 0:
        raise ValueError(f"contracts {contracts} is negative")
    if contracts == 0:
        return ZERO
    raw = KALSHI_TAKER_RATE * contracts * _variance(price)
    return raw.quantize(CENT, rounding=ROUND_CEILING)


def polymarket_fee_per_contract(price: Decimal, category: Category) -> Decimal:
    """Per-share taker fee.

    Polymarket publishes a per-100-share cap alongside theta, but the cap is
    exactly the formula's value at p=0.50 — and ``p * (1 - p)`` peaks there — so
    it can never bind. It is not applied, because a guard that cannot fire reads
    as protection that isn't there.
    """
    _require_price(price)
    return POLYMARKET_TAKER_THETA[category] * _variance(price)


def pair_fee_per_contract(
    kalshi_price: Decimal,
    polymarket_price: Decimal,
    category: Category,
) -> Decimal:
    """Combined cost of holding one contract of each leg to settlement.

    Entry only: settlement itself is free, which is why holding to resolution
    costs roughly half what round-tripping does.
    """
    return kalshi_fee_per_contract(kalshi_price) + polymarket_fee_per_contract(
        polymarket_price, category
    )
