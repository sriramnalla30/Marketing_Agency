"""Shapes that discovery hands to the service. Built from the store only, never from future metric values."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScopeInfo:
    scope_id: str
    region: str  # region, else country, else the scope ID
    country: str
    platform: str
    channel: str
    device: str
    audience: str
    eligible: bool


@dataclass(frozen=True)
class Scenario:
    """One decision snapshot: a request with its places and the deliveries visible at its cutoff."""
    scenario_id: str  # the case ID; internal provenance, not shown as the way to choose
    split: str
    campaign_id: str
    brand: str
    as_of: str
    deadline: str
    objective: str
    success_event: str
    budget_cents: int
    secondary_metric: str
    secondary_operator: str
    limit_pct: float
    question: str
    scopes: tuple[ScopeInfo, ...]
    delivered: tuple[tuple[str, str, str, str], ...]  # (ad_id, scope_id, delivery_id, delivery_date)
    comparison_ids: tuple[str, ...]


@dataclass(frozen=True)
class AdInfo:
    ad_id: str
    campaign_id: str
    brand: str
    source: str  # "campaign" or "peer"
    format: str  # "video", "image" or "text"
    ad_copy: str
    cta: str
