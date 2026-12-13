"""Forecasts from a historical rate. Outcomes and caps round down, so no forecast flatters a plan."""
from __future__ import annotations

import math

# Absorbs float noise such as 10.999999999999998 without moving a real value across a whole number.
SLACK = 1e-9


def projected_outcomes(price_usd: float | None, outcomes: int | None, spend_usd: float | None) -> int | None:
    """Whole outcomes a booking of `price_usd` would buy at the historical rate."""
    if price_usd is None or outcomes is None or not spend_usd:
        return None
    return math.floor(price_usd * outcomes / spend_usd + SLACK)


def projected_net_usd(projected: int, value_usd: float, incentive_usd: float, price_usd: float) -> float:
    return round(projected * (value_usd - incentive_usd) - price_usd, 2)


def capacity_spend_cap_usd(remaining_capacity: int | None, spend_usd: float | None, outcomes: int | None) -> float | None:
    """The most that can be spent before the forecast passes the remaining capacity."""
    if remaining_capacity is None:
        return None
    if remaining_capacity == 0:
        return 0.0
    if not outcomes or spend_usd is None:
        return None
    return math.floor(remaining_capacity * spend_usd / outcomes * 100 + SLACK * 100) / 100
