"""L2: client limits and citations. Everything is recomputed from the EvidenceStore; numbers and
verdicts written in the output are only compared against it."""
from __future__ import annotations

import operator
import re
from collections import defaultdict
from functools import cached_property

from campaign_agent.data.store import EvidenceStore

from .contract import TOLERANCE, OutputRow, is_number, scope_id_of
from .findings import ERROR, INFO, WARNING, Finding

CHECKS = (
    "I1_eligibility", "I2_scope_cap", "I3_ad_limit", "I4_campaign_ad", "I5_citation", "I6_leakage",
    "I7_secondary_rule", "I8_meets_limit", "I9_comparison_ref", "I10_failing_funded",
    "I11_foreign_ref", "I12_capacity",
)
OPERATORS = {"<=": operator.le, ">=": operator.ge}
ANY_DATE = "9999-12-31"  # for membership questions, where the cutoff is checked separately
DELIVERY_MENTION = re.compile(r"\bdelivery_\d+\b")
AD_MENTION = re.compile(r"\bad_\d+\b")


def check_invariants(store: EvidenceStore, rows: list[OutputRow], requests: list[dict]) -> list[Finding]:
    requested = {r["case_id"] for r in requests}
    known = set(store.case_ids("all"))
    findings: list[Finding] = []
    for row in rows:
        if row.case_id not in requested:
            continue  # reported by C2
        if row.case_id not in known:
            findings.append(Finding(row.case_id, "C2_rows", ERROR, "case_id is not in the dataset"))
            continue
        findings += _CaseCheck(store, row).run()
    return findings


class _CaseCheck:
    def __init__(self, store: EvidenceStore, row: OutputRow):
        self.store, self.row = store, row
        self.request = store.request(row.case_id)
        self.as_of = self.request["as_of"]
        self.scopes = {s["scope_id"]: s for s in store.scopes_for_case(row.case_id)}
        self.funded = defaultdict(float)  # (ad_id, scope_id) -> USD
        for item in row.items("allocations_json"):
            ad_id, scope_id, amount = item.get("ad_variant_id"), scope_id_of(item), item.get("allocation_usd")
            if isinstance(ad_id, str) and scope_id and is_number(amount) and amount > 0:
                self.funded[(ad_id, scope_id)] += amount
        self.findings: list[Finding] = []
        self.foreign: set[str] = set()  # reported once, however often it is cited

    def add(self, check: str, severity: str, message: str, *refs: str) -> None:
        self.findings.append(Finding(self.row.case_id, check, severity, message, refs))

    def run(self) -> list[Finding]:
        self.scopes_and_caps()
        self.ad_limits()
        self.funded_ads()
        self.citations()
        self.secondary_rule()
        self.comparisons()
        self.failing_funded()
        return self.findings

    def scopes_and_caps(self) -> None:
        by_scope = defaultdict(float)
        for (_, scope_id), amount in self.funded.items():
            by_scope[scope_id] += amount
        for scope_id, amount in by_scope.items():
            scope = self.scopes.get(scope_id)
            if scope is None:
                self.add("I1_eligibility", ERROR, f"{scope_id} does not belong to this case", scope_id)
                continue
            if scope["eligible"] != 1:
                self.add("I1_eligibility", ERROR, f"{scope_id} is not eligible", scope_id)
            cap = scope["max_spend_usd"]
            if cap is not None and (amount > cap + TOLERANCE or cap == 0):  # no rounding slack on a $0 cap
                self.add("I2_scope_cap", ERROR, f"{scope_id} allocated {amount:g} > scope cap {cap:g}", scope_id)

    def ad_limits(self) -> None:
        in_force = self.store.ad_limits([scope for _, scope in self.funded], self.as_of)
        for (ad_id, scope_id), amount in self.funded.items():
            group = in_force.get((scope_id, ad_id))
            if not group:
                continue
            current = group["current"]
            limit_id, cap, capacity = current["limit_id"], current["max_spend_usd"], current["remaining_capacity"]
            if cap is not None and (amount > cap + TOLERANCE or cap == 0):
                self.add("I3_ad_limit", ERROR,
                         f"{ad_id} in {scope_id} allocated {amount:g} > active limit {cap:g} ({limit_id})", limit_id)
            if capacity is not None:
                self.add("I12_capacity", INFO,
                         f"{ad_id} in {scope_id}: fulfillment cap of {capacity} outcomes ({limit_id}); "
                         "projected outcomes are checked from Step 2", limit_id)

    def funded_ads(self) -> None:
        for ad_id in dict.fromkeys(ad for ad, _ in self.funded):
            ad = self.store.ad(ad_id)
            if ad is None:
                self.add("I4_campaign_ad", ERROR, f"{ad_id} does not exist", ad_id)
            elif ad["ad_source"] != "campaign":
                self.add("I4_campaign_ad", ERROR, f"{ad_id} is a peer ad and cannot be funded", ad_id)
            elif ad["campaign_id"] != self.request["campaign_id"]:
                self.add("I4_campaign_ad", ERROR, f"{ad_id} belongs to {ad['campaign_id']}", ad_id)

    def citations(self) -> None:
        sources = [item.get("source_id") for item in self.row.items("evidence_refs_json")]
        for source_id in dict.fromkeys(s for s in sources if isinstance(s, str) and s):
            record = self.store.lookup(source_id)
            if record is None:
                self.add("I5_citation", ERROR, f"{source_id} does not resolve to a record", source_id)
            elif source_id.startswith("case_") and source_id != self.row.case_id:
                self.add("I5_citation", ERROR, f"{source_id} is another case", source_id)
            elif source_id.startswith("campaign_") and source_id != self.request["campaign_id"]:
                self.add("I5_citation", ERROR, f"{source_id} is another campaign", source_id)
            elif not self.store.visible_at(source_id, self.as_of):
                self.add("I6_leakage", ERROR, f"{source_id} is dated after as_of {self.as_of}", source_id)
            else:
                self.ownership(source_id, record)

    def ownership(self, source_id: str, record: dict) -> None:
        if source_id not in self.foreign and self._is_foreign(source_id, record):
            self.foreign.add(source_id)
            self.add("I11_foreign_ref", WARNING,
                     f"{source_id} is not part of this case, its campaign or its peers", source_id)

    def _is_foreign(self, source_id: str, record: dict) -> bool:
        """A record belongs to a case through its ad, scope or delivery."""
        kind = source_id.split("/")[0].rsplit("_", 1)[0]
        if kind == "ad":
            return source_id not in self.allowed["ads"]
        if kind in ("scope", "ad-limit"):
            return record["scope_id"] not in self.allowed["scopes"]
        if kind in ("delivery", "outcome-report", "secondary-report", "video-segment"):
            return record["delivery_id"] not in self.allowed["deliveries"]
        if kind == "ab-test":  # a comparison, or one of its arms
            arm_deliveries = record.get("delivery_ids") or [arm["delivery_id"] for arm in record["arms"]]
            return not self.allowed["deliveries"].intersection(arm_deliveries)
        return False  # the case and its campaign are checked by I5

    @cached_property
    def allowed(self) -> dict:
        """Ads, scopes and deliveries of this case, its campaign's ads, peers and IDs in the question."""
        question, campaign_id = self.request["question"], self.request["campaign_id"]
        own = self.store.deliveries_for_scopes(list(self.scopes), ANY_DATE)
        peers = self.store.peer_context(campaign_id, ANY_DATE)["deliveries"]
        named = [self.store.delivery(i, ANY_DATE) for i in DELIVERY_MENTION.findall(question)]
        deliveries = [*own, *peers, *(d for d in named if d)]
        return {
            "ads": {a["ad_id"] for a in self.store.ads_for_campaign(campaign_id)} | set(AD_MENTION.findall(question)),
            "scopes": set(self.scopes) | {d["scope_id"] for d in deliveries},
            "deliveries": {d["delivery_id"] for d in deliveries},
        }

    def _secondaries(self):
        for item in self.row.items("decision_metrics_json"):
            if isinstance(item.get("secondary"), dict):
                yield item.get("ad_variant_id"), scope_id_of(item), item["secondary"]

    def secondary_rule(self) -> None:
        sign, limit = self.request["secondary_operator"], self.request["secondary_limit_pct"]
        for ad_id, scope_id, secondary in self._secondaries():
            label = f"{ad_id} in {scope_id}"
            stated = secondary.get("limit")
            if secondary.get("operator") != sign or not is_number(stated) or abs(stated - limit) > 1e-9:
                self.add("I7_secondary_rule", ERROR,
                         f"{label}: states {secondary.get('operator')} {stated}, the request says {sign} {limit:g}")
            value, verdict = secondary.get("value"), secondary.get("meets_limit")
            if not is_number(value):
                continue
            if secondary.get("unit") != "percent":
                self.add("I8_meets_limit", WARNING,
                         f"{label}: unit {secondary.get('unit')!r} cannot be compared with a percent limit")
            elif verdict is None:
                self.add("I8_meets_limit", WARNING, f"{label}: value {value:g} given but meets_limit is null")
            elif isinstance(verdict, bool) and verdict != OPERATORS[sign](value, limit):
                self.add("I8_meets_limit", ERROR,
                         f"{label}: meets_limit is {str(verdict).lower()} but {value:g} {sign} {limit:g} says otherwise")

    def comparisons(self) -> None:
        for item in self.row.items("comparisons_json"):
            if item.get("status") != "analyzed":
                continue
            comparison_id = item.get("comparison_id")
            record = self.store.lookup(comparison_id) if isinstance(comparison_id, str) else None
            if not record or "arms" not in record:
                self.add("I9_comparison_ref", ERROR, f"comparison {comparison_id!r} does not exist")
                continue
            if not self.store.visible_at(comparison_id, self.as_of):
                self.add("I6_leakage", ERROR, f"{comparison_id} is dated after as_of {self.as_of}", comparison_id)
            else:
                self.ownership(comparison_id, record)
            known = {arm["arm_id"] for arm in record["arms"]}
            arms = item.get("arms") if isinstance(item.get("arms"), list) else []
            if not all(isinstance(a, str) for a in arms) or set(arms) != known:  # a finding covers every arm
                self.add("I9_comparison_ref", ERROR,
                         f"{comparison_id} has arms {sorted(known)}, the output lists {arms}", comparison_id)

    def failing_funded(self) -> None:
        sign, limit = self.request["secondary_operator"], self.request["secondary_limit_pct"]

        def fails(secondary: dict) -> bool:
            value = secondary.get("value")
            breaks = is_number(value) and secondary.get("unit") == "percent" and not OPERATORS[sign](value, limit)
            return breaks or secondary.get("meets_limit") is False

        secondaries = list(self._secondaries())
        for ad_id, scope_id in self.funded:
            entries = [s for a, c, s in secondaries if (a, c) == (ad_id, scope_id)]
            if not entries:
                self.add("I10_failing_funded", WARNING, f"{ad_id} in {scope_id} is funded without decision metrics")
            elif any(fails(s) for s in entries):
                self.add("I10_failing_funded", WARNING,
                         f"{ad_id} in {scope_id} is funded although it fails the secondary limit")
