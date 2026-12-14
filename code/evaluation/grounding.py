"""L3: the words of a row. Every number in a text must come from the records, the request or the row's own figures;
every ID it names must exist at the cutoff, and a report, delivery, note or test named in the prose must be cited;
what is funded or compared must cite its deliveries; prose may say one thing caused another only where a randomised
comparison is shown. Written apart from the agent's grounding guard, so that one
mistake cannot pass both. It judges our own output: the worked answers do their own arithmetic."""
from __future__ import annotations

import math
import re
import subprocess
from dataclasses import asdict
from functools import lru_cache

from campaign_agent.data.dossier import build_dossier, strip_audit
from campaign_agent.data.store import EvidenceStore
from campaign_agent.metrics.engine import compute, result_of

from .contract import OutputRow, is_number, scope_id_of
from .findings import WARNING, Finding

CHECKS = ("L3_grounding", "L3_evidence", "L3_claim")
RECORD_ID = re.compile(r"\b(?:case|campaign|ad|scope|delivery|outcome-report|secondary-report|ad-limit|ab-test|"
                       r"video-segment)_\d+\b")
DATE = re.compile(r"(?<![\w-])(\d{4})-(\d{2})-(\d{2})(?![\w-])")
CLOCK = re.compile(r"(?<![\w:])(\d{1,2}):(\d{2}(?:\.\d+)?)")
NUMBER = re.compile(r"(?<![\w.])(\$?)(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(%?)")
ENTITIES = ("case_", "campaign_", "ad_", "scope_")  # who and where, not a record that needs citing
# "ad 13", "scopes 29 and 110": a name written as prose, so its number is not a figure.
# A list ends at its "and": in "ads 12 and 13, 777 orders" the last number is a figure.
NAMED = re.compile(r"\b(?:(ad|scope|campaign|delivery)\s+(\d+)"
                   r"|(ads|scopes|campaigns|deliveries)\s+(\d+(?:\s*,\s*\d+)*\s*,?\s+(?:and|or)\s+\d+))"
                   r"(?![\d%]|[.,]\d)", re.IGNORECASE)
KINDS = {"ads": "ad", "scopes": "scope", "campaigns": "campaign", "deliveries": "delivery"}
UNIT = re.compile(r"\bper\s+(?:100|1,?000)\b", re.IGNORECASE)  # "clicks per 100 starts": a unit, not a figure
MONEY_NAME = re.compile(r"usd|spend|price|budget|cost|value|net|cap|primary")
RATE_NAME = re.compile(r"pct|rate|secondary|retention|share|per_100")
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
_DAY = r"\d{1,2}(?:st|nd|rd|th)?(?:\s*[\u2013-]\s*\d{1,2}(?:st|nd|rd|th)?)?(?!\d)"
PROSE_DATE = re.compile(rf"\b(?:{_MONTH}\s+{_DAY}|{_DAY}\s+{_MONTH})(?:,?\s+\d{{4}})?")  # "June 6", "6 Jun 2026"
RANDOM = re.compile(r"\brandom", re.IGNORECASE)
UNRANDOM = re.compile(r"\b(?:not|no|never|without|non)\b[^.;]{0,30}?random|random\w*[^.;]{0,30}?\b(?:failed|broke)",
                      re.IGNORECASE)
CAUSAL = re.compile(r"\b(?:caused|drove|led to|proves|proved|is why)\b", re.IGNORECASE)
# A sentence that denies, doubts or asks is not a claim.
HEDGED = re.compile(r"\b(?:not|no|cannot|never|without|nor|whether|which|unclear|unknown|would|could|may|might)\b|n't\b",
                    re.IGNORECASE)
DURATION = re.compile(rb"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
COUNTING = {0.0, 1.0, 2.0}  # "both of the 2 arms": never a price or a rate
SLACK_S = 1.0  # a sampled frame may sit just outside the second a segment is recorded with


def _walk(value, key: str = ""):
    """Every (dotted path, leaf) of a nested structure."""
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _walk(item, f"{key}.{name}" if key else str(name))
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _walk(item, key)
    else:
        yield key, value


def _numbers_in(text: str):
    """(dollar, number, percent) for each number that is not part of an ID, a date or a timestamp."""
    plain = CLOCK.sub(" ", DATE.sub(" ", RECORD_ID.sub(" ", text)))
    return NUMBER.findall(plain)


class _Known:
    """The figures that back a text: all of them, those that are money, and those that are rates."""

    def __init__(self):
        self.any, self.money, self.rate = set(), set(), set()

    def add(self, number: float, *kinds: set):
        self.any.add(number)
        for kind in kinds:
            kind.add(number)

    def typed(self, path: str, number: float):
        """Files a figure under money or rate by the name it is stored under."""
        if RATE_NAME.search(path) and "usd" not in path:
            self.add(number, self.rate)
        elif MONEY_NAME.search(path):
            self.add(number, self.money)
        else:
            self.add(number)


def _known(sources) -> tuple[_Known, str]:
    """(figures, all the text) the sources hold."""
    known, texts = _Known(), []
    for path, value in _walk(sources):
        if is_number(value):
            known.typed(path, float(value))
            if path.endswith("_ms"):
                known.add(value / 1000)
        elif isinstance(value, str):
            texts.append(value)
            for dollar, number, percent in _numbers_in(PROSE_DATE.sub(" ", value)):
                plain = float(number.replace(",", ""))
                kinds = [known.money] if dollar else []
                known.add(plain, *kinds, *([known.rate] if percent else []))
    return known, "\n".join(texts)


def _figures(row: OutputRow, request: dict) -> list[tuple[str, float]]:
    """The row's own numbers (checked elsewhere) and what follows from them by one step of arithmetic."""
    spent = [a.get("allocation_usd") for a in row.items("allocations_json")]
    total = sum(v for v in spent if is_number(v))
    found = [*spent, total, row.cells.get("unallocated_budget_usd")]
    if is_number(request.get("budget_usd")):
        found.append(request["budget_usd"] - total)
    for item in row.items("comparisons_json"):
        cost, available = item.get("estimated_cost_usd"), item.get("available_for_test_usd")
        arms = max(len(item["arms"]) if isinstance(item.get("arms"), list) else 0, 2)
        found += [cost, available]
        if is_number(cost):
            found += [cost / arms, cost / 2]
            if is_number(available):
                found += [cost - available, available / arms]
    named = [("usd", value) for value in found]
    named += list(_walk(row.items("decision_metrics_json"), "metrics"))
    numbers = []
    for path, value in named:
        try:
            numbers.append((path, float(value)))
        except (TypeError, ValueError, OverflowError):
            continue
    return numbers


def _names(text: str) -> tuple[list[str], str]:
    """(IDs the prose names by number, the text without them)."""
    ids: list[str] = []

    def take(match):
        kind = (match.group(1) or match.group(3)).lower()
        kind = KINDS.get(kind, kind)
        ids.extend(f"{kind}_{int(n):02d}" for n in re.findall(r"\d+", match.group(2) or match.group(4)))
        return " "

    rest = NAMED.sub(take, text)
    return ids, rest


def _one_more_bad(dossier: dict, bundle) -> list[float]:
    """The rate of each sample after one more bad event: the "what if" a rationale may answer."""
    request = dossier["request"]
    step = 1 if request.get("secondary_operator") == "<=" else -1
    results = [c.result for c in bundle.candidates]
    results += [result_of([d], request, request.get("outcome_value_usd")) for d in dossier["referenced"]["deliveries"]]
    found = []
    for result in results:
        sample = result.secondary
        if sample.numerator is not None and sample.denominator and 0 <= sample.numerator + step <= sample.denominator:
            found.append(round(100 * (sample.numerator + step) / sample.denominator, 2))
    return found


def _forecasts(request: dict, bundle, terms: list) -> list[tuple[str, float]]:
    """Outcomes, and net value, that a booking at its accepted price would bring at the historical rate."""
    def stated(kind, candidate):
        matches = [t for t in terms if t.get("kind") == kind and is_number(t.get("value"))
                   and t.get("ad_id") in (candidate.ad_id, None) and t.get("scope_id") in (candidate.scope_id, None)]
        best = max(matches, key=lambda t: (t.get("ad_id") is not None, t.get("scope_id") is not None), default=None)
        return best["value"] if best else None

    found = []
    for candidate in bundle.candidates:
        price, result = stated("booking_price", candidate), candidate.result
        if result.outcomes is None or not result.spend_usd:
            continue
        value = stated("outcome_value", candidate)
        value = request.get("outcome_value_usd") if value is None else value
        margin = value - (request.get("incentive_cost_usd") or 0) if is_number(value) else None
        if margin is not None:  # what the history returned, at the value the accepted terms give
            net = result.outcomes * margin - result.spend_usd
            found += [("net_usd", round(net, 2)), ("net_usd", round(net / result.spend_usd, 4))]
        if price is None:
            continue
        outcomes = math.floor(price * result.outcomes / result.spend_usd + 1e-9)
        found.append(("outcomes", outcomes))
        if margin is not None and price:
            net = outcomes * margin - price
            found += [("net_usd", round(net, 2)), ("net_usd", round(net / price, 4))]
    return found


@lru_cache(maxsize=None)
def _length_s(path: str) -> float | None:
    """Seconds of a video file; None if it cannot be read."""
    try:
        import imageio_ffmpeg
        done = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-i", path], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=60, check=False)
    except (ImportError, OSError, RuntimeError, subprocess.SubprocessError):
        return None
    found = DURATION.search(done.stderr)
    if not found:
        return None
    hours, minutes, seconds = found.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _videos(store: EvidenceStore, row: OutputRow, dossier: dict) -> list[tuple[float, float]]:
    """The whole length of each video a creative recommendation is about: it may point at a second that never ran."""
    about = {item.get(key) for item in row.items("creative_recommendations_json")
             for key in ("ad_variant_id", "source_id") if isinstance(item.get(key), str)}
    lengths = [_length_s(str(store.dataset_dir / path)) for ad in dossier["ads"]
               if ad["ad_id"] in about and ad.get("media_type") == "video" for path in ad["media_paths"]]
    return [(0.0, length) for length in lengths if length]


def _backed(number: str, known: set) -> bool:
    """The number is one of the known ones, possibly rounded to the places it is written with. A figure written
    whole must be within half a percent: 6.94 is not "7". A loss or a shortfall may be written as its size."""
    value = float(number.replace(",", ""))
    places = len(number.partition(".")[2])
    slack = math.inf if places else 0.005 * value
    return any(abs(abs(round(k, places)) - value) < 1e-9 and abs(abs(k) - value) <= slack + 1e-9 for k in known)


def _texts(row: OutputRow):
    """(where, text) of every free-text field."""
    yield "rationale", row.cells.get("rationale") or ""
    for column, keys in (("comparisons_json", ("finding", "decision_rule")),
                         ("creative_recommendations_json", ("reason", "proposed_change", "reference")),
                         ("evidence_refs_json", ("detail",))):
        for item in row.items(column):
            for key in keys:
                if isinstance(item.get(key), str):
                    yield f"{column}.{key}", item[key]


def _times(dossier: dict) -> list[tuple[float, float]]:
    """The stretches of video, in seconds, that any delivery of the case played."""
    groups = (dossier["deliveries"], dossier["referenced"]["deliveries"], dossier["peer"]["deliveries"])
    return [(s["segment_start_ms"] / 1000, s["segment_end_ms"] / 1000)
            for group in groups for d in group for s in d["video_segments"]]


def _check_text(store, row, request, dossier, known: _Known, shown, cited) -> list[Finding]:
    findings, played = [], _times(dossier)
    in_files = _videos(store, row, dossier)

    def warn(message, *refs):
        findings.append(Finding(row.case_id, "L3_grounding", WARNING, message, refs))

    for where, text in _texts(row):
        names, figures = _names(UNIT.sub(" ", text))
        stretches = played + in_files if where.startswith("creative_recommendations_json") else played
        for dollar, number, percent in _numbers_in(PROSE_DATE.sub(" ", figures)):
            if not (dollar or percent) and float(number.replace(",", "")) in COUNTING:
                continue
            if not _backed(number, known.money if dollar else known.rate if percent else known.any):
                warn(f"{where}: {dollar}{number}{percent} is in no record, request or figure of the row", number)
        for minutes, seconds in CLOCK.findall(text):
            at = int(minutes) * 60 + float(seconds)
            if f"{minutes}:{seconds}" not in shown \
                    and not any(start - SLACK_S <= at <= end + SLACK_S for start, end in stretches):
                warn(f"{where}: {minutes}:{seconds} is inside no stretch of video that played", f"{minutes}:{seconds}")
        for source_id in [*names, *RECORD_ID.findall(text)]:
            if source_id == row.case_id:
                continue
            if not store.visible_at(source_id, request["as_of"]):
                warn(f"{where}: {source_id} does not exist or was not visible at as_of", source_id)
            elif source_id not in cited and not source_id.startswith(ENTITIES) and where != "evidence_refs_json.detail":
                warn(f"{where}: {source_id} is named but not cited in evidence_refs", source_id)
    return findings


def _randomised(test: dict) -> bool:
    """The records say the arms were drawn at random, and nowhere that they were not."""
    notes = " ".join(str(a.get("assignment_method") or "") for a in test["arms"])
    return bool(RANDOM.search(notes)) and not UNRANDOM.search(notes)


def _claims(sentence: str) -> bool:
    """A cause is stated: a sentence that denied, doubted or asked before the verb is not a claim."""
    verb = CAUSAL.search(sentence)
    return bool(verb) and not HEDGED.search(sentence[:verb.start()])


def _check_claims(row, dossier) -> list[Finding]:
    """History shows what happened together; only a randomised comparison, shown in the row, shows cause."""
    tests = {t["comparison_id"]: t for t in dossier["ab_tests"]}
    shown = [tests[c["comparison_id"]] for c in row.items("comparisons_json")
             if c.get("status") == "analyzed" and isinstance(c.get("comparison_id"), str) and c["comparison_id"] in tests]
    if shown and all(map(_randomised, shown)):
        return []
    return [Finding(row.case_id, "L3_claim", WARNING,
                    f"{where}: states a cause but the row shows no randomised comparison: {sentence.strip()}", ())
            for where, text in _texts(row)
            for sentence in re.split(r"(?<=[.;!?])\s+", text)
            if _claims(sentence)]


def _check_evidence(store, row, request, dossier, cited) -> list[Finding]:
    findings = []

    def warn(message, *refs):
        findings.append(Finding(row.case_id, "L3_evidence", WARNING, message, refs))

    for allocation in row.items("allocations_json"):
        ad_id, scope_id, amount = allocation.get("ad_variant_id"), scope_id_of(allocation), allocation.get("allocation_usd")
        if not (is_number(amount) and amount > 0 and isinstance(ad_id, str) and isinstance(scope_id, str)):
            continue
        ran = [d["delivery_id"] for d in store.deliveries_for_scopes([scope_id], request["as_of"])
               if d["ad_id"] == ad_id]
        if ran and not set(ran) & cited:
            warn(f"{ad_id} in {scope_id} is funded but none of its deliveries is cited", ad_id, scope_id)

    arms: dict = {}
    for test in dossier["ab_tests"]:
        for arm in test["arms"]:
            arms.setdefault(test["comparison_id"], {}).setdefault(arm["arm_id"], set()).add(arm["delivery_id"])
    for item in row.items("comparisons_json"):
        comparison_id = item.get("comparison_id")
        if item.get("status") != "analyzed" or not isinstance(comparison_id, str):
            continue
        if comparison_id not in cited:
            warn(f"{comparison_id} is analysed but not cited", comparison_id)
        for arm_id, deliveries in arms.get(comparison_id, {}).items():
            if not deliveries & cited:
                warn(f"{comparison_id}: no delivery of {arm_id} is cited", comparison_id, arm_id)
    return findings


def check_grounding(store: EvidenceStore, rows: list[OutputRow], requests: list[dict],
                    traces: dict | None = None) -> list[Finding]:
    """With traces, the forecasts from the booking prices the run accepted are recomputed and allowed too."""
    requested = {r["case_id"] for r in requests}
    known_cases = set(store.case_ids("all"))
    findings: list[Finding] = []
    for row in rows:
        if row.case_id not in requested or row.case_id not in known_cases:
            continue
        dossier = strip_audit(build_dossier(store, row.case_id))
        request = dossier["request"]
        cited = {i.get("source_id") for i in row.items("evidence_refs_json") if isinstance(i.get("source_id"), str)}
        bundle = compute(dossier)
        known, shown = _known({"request": request, "dossier": dossier, "bundle": asdict(bundle)})
        terms = ((traces or {}).get(row.case_id) or {}).get("terms") or []
        for path, number in [*_figures(row, request), *_forecasts(request, bundle, terms)]:
            known.typed(path, number)
        for rate in _one_more_bad(dossier, bundle):
            known.add(rate, known.rate)
        findings += _check_text(store, row, request, dossier, known, shown, cited)
        findings += _check_evidence(store, row, request, dossier, cited)
        findings += _check_claims(row, dossier)
    return findings
