"""A binding rule stated in words, with the place it was stated."""
from __future__ import annotations

from dataclasses import dataclass, field

KINDS = (
    "outcome_value", "booking_price", "max_bookings", "shared_cap", "min_confirmed_outcomes", "conditional_test",
    "creative_condition", "project_from_price", "no_rollout", "test_option", "min_media_per_arm",
)


@dataclass(frozen=True)
class Term:
    kind: str
    source_id: str
    quote: str
    ad_id: str | None = None
    ad_ids: tuple = ()
    scope_id: str | None = None
    value: float | None = None
    count: int | None = None
    effective_on: str | None = None
    text: str | None = None
    fields: dict = field(default_factory=dict)
