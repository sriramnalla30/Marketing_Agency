"""Turns a funding order into amounts. The model may choose the order; only this code chooses a number."""
from __future__ import annotations

import math

from .constrain import CENT, Constraints


def fill(constraints: Constraints, order=None) -> list[dict]:
    """Give each pair in turn all it may take. `order` is [(ad_id, scope_id)]; default is best first."""
    if order is None:
        order = [(o.ad_id, o.scope_id) for o in constraints.ranked()]
    left = constraints.budget
    scope_left = dict(constraints.scope_caps)
    group_left = [cap for _, cap in constraints.group_caps]
    funded: dict[tuple, float] = {}

    for ad_id, scope_id in order:
        if constraints.max_bookings is not None and len(funded) >= constraints.max_bookings:
            break
        option = constraints.option(ad_id, scope_id)
        if option is None or option.blocked or (ad_id, scope_id) in funded:
            continue
        groups = [i for i, (ads, _) in enumerate(constraints.group_caps) if ad_id in ads]
        limits = [option.cap_usd, left, scope_left.get(scope_id), *(group_left[i] for i in groups)]
        room = min(value for value in limits if value is not None)
        if option.booking_price is None:
            amount = math.floor(room * 100 + 1e-6) / 100
        elif option.booking_price <= room + CENT:
            amount = option.booking_price
        else:
            continue  # a booking is bought whole or not at all
        if amount <= 0:
            continue

        funded[(ad_id, scope_id)] = amount
        left = round(left - amount, 2)
        if scope_left.get(scope_id) is not None:
            scope_left[scope_id] = round(scope_left[scope_id] - amount, 2)
        for i in groups:
            group_left[i] = round(group_left[i] - amount, 2)

    return [{"ad_variant_id": ad_id, "scope": {"scope_id": scope_id}, "allocation_usd": money(amount)}
            for (ad_id, scope_id), amount in funded.items()]


def money(value: float) -> int | float:
    """A whole amount as an integer, anything else to the cent."""
    rounded = round(value, 2)
    return int(rounded) if rounded == int(rounded) else rounded
