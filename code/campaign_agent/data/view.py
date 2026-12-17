"""The shared store as one changed decision sees it: the user's budget, dates and limit for one request. Everything
else is the store's own answer, and nothing the store holds is ever written to."""
from __future__ import annotations

from decimal import Decimal

from ..application.contracts import Patch
from .store import id_number

ANY_DATE = "9999-12-31"  # for listing everything, so that what lies after the cutoff can be named


class RequestView:
    def __init__(self, store, scenario_id: str, patch: Patch = Patch()):
        self._store, self._scenario_id = store, scenario_id
        changes = {
            "budget_usd": None if patch.budget_cents is None else float(Decimal(patch.budget_cents) / 100),
            "as_of": patch.as_of,
            "decision_deadline": patch.deadline,
            "secondary_limit_pct": None if patch.secondary_limit_pct is None else float(patch.secondary_limit_pct),
        }
        self._changes = {name: value for name, value in changes.items() if value is not None}

    def __getattr__(self, name: str):
        """Dated evidence methods take their cutoff from the caller, so the store answers them itself."""
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self._store, name)

    def request(self, case_id: str, trace: list | None = None) -> dict:
        request = self._store.request(case_id, trace)  # already a copy of its own
        if case_id == self._scenario_id:
            request.update(self._changes)
        return request

    def lookup(self, source_id: str, trace: list | None = None) -> dict | None:
        record = self._store.lookup(source_id, trace)
        if record is not None and source_id == self._scenario_id:
            record.update(self._changes)
        return record

    def hidden_after_cutoff(self, case_id: str, trace: list | None = None) -> dict:
        """The store names what its own cutoff hides; a moved cutoff hides other records."""
        if case_id != self._scenario_id or "as_of" not in self._changes:
            return self._store.hidden_after_cutoff(case_id, trace)
        as_of, store = self._changes["as_of"], self._store
        scope_ids = [s["scope_id"] for s in store.scopes_for_case(case_id)]
        delivery_ids = [d["delivery_id"] for d in store.deliveries_for_scopes(scope_ids, ANY_DATE)]

        def late(groups: dict, column: str) -> list:
            return sorted((r[column] for g in groups.values() for r in g["history"] if r["reported_on"] > as_of),
                          key=id_number)

        return {
            "outcome_reports": late(store.outcomes(delivery_ids, ANY_DATE), "report_id"),
            "secondary_reports": late(store.secondaries(delivery_ids, ANY_DATE), "report_id"),
            "ad_limits": late(store.ad_limits(scope_ids, ANY_DATE), "limit_id"),
        }
