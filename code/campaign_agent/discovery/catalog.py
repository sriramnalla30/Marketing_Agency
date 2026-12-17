"""What exists in one version of the dataset: brands, decision snapshots, placements and the ads that were delivered.

Built from the store only. It holds metadata and never a metric value, so nothing in it can leak a later result; a
changed cutoff is answered by asking the store again, not by this index.
"""
from __future__ import annotations

from collections import Counter

from ..application.contracts import AdItem
from ..data.store import EvidenceStore, id_number
from .types import AdInfo, Scenario, ScopeInfo
from ..format import ad_label, cents, day

HISTORY_NOTE = "Delivery history, not eligibility."


def run_key(run: dict) -> tuple:
    """What makes two delivery reports one run: each decision snapshot keeps its own copy of the runs it saw."""
    return (run["ad_id"], run["delivery_date"], run["spend_usd"], run["impressions"], run["clicks"])


class Catalog:
    def __init__(self, scenarios: dict[str, Scenario], ads: dict[str, AdInfo], titles: dict[str, str],
                 brands: dict[str, str], data_version: str, workspace: str, runs: dict[str, int]):
        self.scenarios, self.ads = scenarios, ads
        self._runs = runs  # delivery ID -> a hash that is the same for copies of one run
        self.data_version, self.workspace = data_version, workspace
        self._titles, self._brands = titles, brands
        self._by_campaign: dict[str, list[Scenario]] = {}
        for scenario_id in sorted(scenarios, key=id_number):
            scenario = scenarios[scenario_id]
            self._by_campaign.setdefault(scenario.campaign_id, []).append(scenario)

    @classmethod
    def build(cls, store: EvidenceStore, data_version: str, workspace: str = "local") -> "Catalog":
        """Both splits, because a user asks about the archive and not about a split."""
        requests = {case_id: store.request(case_id) for case_id in store.case_ids("all")}
        ads, titles, brands = {}, {}, {}
        for campaign_id in sorted({r["campaign_id"] for r in requests.values()}, key=id_number):
            records = store.ads_for_campaign(campaign_id)
            titles[campaign_id] = store.brief(campaign_id)["title"]
            names = Counter(a["brand"] for a in records if a["ad_source"] == "campaign")
            brands[campaign_id] = names.most_common(1)[0][0] if names else titles[campaign_id].split("·")[0].strip()
            for a in records:
                ads[a["ad_id"]] = AdInfo(ad_id=a["ad_id"], campaign_id=campaign_id, brand=a["brand"],
                                         source=a["ad_source"], format=a["media_type"] or "text",
                                         ad_copy=a["ad_copy"] or "", cta=a["cta"] or "")
        runs: dict[str, int] = {}
        scenarios = {
            case_id: _scenario(store, case_id, request, brands[request["campaign_id"]], ads, runs)
            for case_id, request in requests.items()
        }
        return cls(scenarios, ads, titles, brands, data_version, workspace, runs)

    @property
    def key(self) -> tuple[str, str]:
        """What any cache of this catalog must be keyed by."""
        return (self.workspace, self.data_version)

    def brands(self) -> list[dict]:
        order = sorted(self._brands, key=lambda c: (self._brands[c].casefold(), id_number(c)))
        return [{"brand": self._brands[c], "campaign_id": c, "title": self._titles[c]} for c in order]

    def brand_of(self, campaign_id: str) -> str:
        return self._brands[campaign_id]

    def scenarios_of(self, campaign_id: str) -> tuple[Scenario, ...]:
        return tuple(self._by_campaign.get(campaign_id, ()))

    def regions(self, campaign_id: str | None = None) -> tuple[str, ...]:
        scenarios = self.scenarios.values() if campaign_id is None else self.scenarios_of(campaign_id)
        return tuple(sorted({scope.region for s in scenarios for scope in s.scopes}))

    def inventory(self, campaign_id: str, regions=(), ad_ids=(), formats=(), as_of: str | None = None,
                  only: Scenario | None = None) -> list[AdItem]:
        """Each ad of the client that was delivered in a matching placement, once, ineligible placements included.
        `as_of`: nothing delivered or decided after it is counted. `only`: what one decision saw."""
        wanted = {region.casefold() for region in regions}
        places, deliveries, scenarios, eligible = {}, {}, {}, {}
        for scenario in (only,) if only else self.scenarios_of(campaign_id):
            scopes = {scope.scope_id: scope for scope in scenario.scopes}
            for ad_id, scope_id, delivery_id, delivered_on in scenario.delivered:
                scope = scopes[scope_id]
                if (wanted and scope.region.casefold() not in wanted) or (ad_ids and ad_id not in ad_ids) \
                        or (formats and self.ads[ad_id].format not in formats) \
                        or (as_of and delivered_on > as_of):
                    continue
                places.setdefault(ad_id, set()).add(scope.region)
                deliveries.setdefault(ad_id, set()).add(self._runs[delivery_id])
                scenarios.setdefault(ad_id, set()).update(
                    () if as_of and scenario.as_of > as_of else (scenario.scenario_id,))
                eligible.setdefault(ad_id, set()).add(scope.eligible)
        return [
            AdItem(ad_id=ad_id, ad_label=ad_label(ad_id, self.ads[ad_id].format), format=self.ads[ad_id].format,
                   ad_copy=self.ads[ad_id].ad_copy, cta=self.ads[ad_id].cta, regions=tuple(sorted(places[ad_id])),
                   deliveries=len(deliveries[ad_id]), scenarios=len(scenarios[ad_id]), note=_note(eligible[ad_id]))
            for ad_id in sorted(places, key=id_number)
        ]

    def explore(self) -> dict:
        brands = [
            {**row, "scenarios": len(self.scenarios_of(row["campaign_id"])),
             "regions": list(self.regions(row["campaign_id"])),
             "ads": [ad.model_dump(mode="json") for ad in self.inventory(row["campaign_id"])]}
            for row in self.brands()
        ]
        delivered = {d[0] for s in self.scenarios.values() for d in s.delivered}
        return {"brands": brands, "examples": self._examples(),
                "coverage": {"brands": len(brands), "scenarios": len(self.scenarios), "ads": len(delivered)}}

    def requests(self) -> list[dict]:
        return [{"id": s.scenario_id, "brand": s.brand, "as_of": s.as_of, "question": s.question}
                for s in (self.scenarios[i] for i in sorted(self.scenarios, key=id_number))]

    def _examples(self) -> list[dict]:
        """Questions this data can answer, taken from the campaign with the most comparable decisions."""
        comparable = {}
        for scenario_id in sorted(self.scenarios, key=id_number):
            scenario = self.scenarios[scenario_id]
            for scope in scenario.scopes:
                if scope.eligible and len({d[0] for d in scenario.delivered if d[1] == scope.scope_id}) > 1:
                    comparable.setdefault(scenario.campaign_id, []).append((scenario, scope.region))
        if not comparable:
            return []
        campaign_id = min(comparable, key=lambda c: (-len(comparable[c]), id_number(c)))
        brand, (scenario, region) = self._brands[campaign_id], comparable[campaign_id][0]
        return [
            {"label": "What ran", "message": f"Which {brand} ads ran in {region}?"},
            {"label": "Compare ads", "message": f"Which {brand} ad worked best in {region}?"},
            {"label": "Plan a booking",
             "message": f"What should I book for {brand} in {region} as of {day(scenario.as_of)}?"},
        ]


def _note(eligible: set) -> str:
    if eligible == {True}:
        return HISTORY_NOTE
    which = "Every" if eligible == {False} else "At least one"
    return f"{HISTORY_NOTE} {which} placement listed was ineligible for booking."


def _scope(row: dict) -> ScopeInfo:
    return ScopeInfo(scope_id=row["scope_id"], region=row["region"] or row["country"] or row["scope_id"],
                     country=row["country"] or "", platform=row["platform"] or "", channel=row["channel"] or "",
                     device=row["device"] or "", audience=row["audience"] or "", eligible=row["eligible"] == 1)


def _scenario(store: EvidenceStore, case_id: str, request: dict, brand: str, ads: dict, runs: dict) -> Scenario:
    scopes = tuple(_scope(row) for row in store.scopes_for_case(case_id))
    as_of, campaign_id = request["as_of"], request["campaign_id"]
    # Only the client's own ads count as delivered: a competitor's run is context, never something to list or book.
    deliveries = [
        d for d in store.deliveries_for_scopes([s.scope_id for s in scopes], as_of)
        if d["ad_id"] in ads and ads[d["ad_id"]].source == "campaign" and ads[d["ad_id"]].campaign_id == campaign_id
    ]
    tests = store.ab_tests([d["delivery_id"] for d in deliveries], as_of)
    runs.update((d["delivery_id"], hash(run_key(d))) for d in deliveries)
    return Scenario(
        scenario_id=case_id, split=request["split"], campaign_id=campaign_id, brand=brand, as_of=as_of,
        deadline=request["decision_deadline"] or "", objective=request["objective"],
        success_event=request["success_event"], budget_cents=cents(request["budget_usd"]),
        secondary_metric=request["secondary_metric"], secondary_operator=request["secondary_operator"],
        limit_pct=request["secondary_limit_pct"], question=request["question"] or "", scopes=scopes,
        delivered=tuple((d["ad_id"], d["scope_id"], d["delivery_id"], d["delivery_date"]) for d in deliveries),
        comparison_ids=tuple(t["comparison_id"] for t in tests),
    )
