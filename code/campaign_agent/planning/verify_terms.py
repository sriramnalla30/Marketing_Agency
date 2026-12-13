"""A model reads the rules; code accepts only what the source text really says."""
from __future__ import annotations

import re
from datetime import date

from .spec import client_ads
from .terms import KINDS, Term

# A number on its own: digits inside IDs such as ad_09 or dates such as 2026-12-15 do not count.
NUMBER = re.compile(r"(?<![\w.\-])\$?(\d[\d,]*(?:\.\d+)?)(?![\w\-])")
WORDS = {word: n for n, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
AD_MENTION = re.compile(r"\bad_\d+\b")
QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
NUMERIC_FIELDS = ("total_usd", "arm_price_usd", "fee_usd", "arms", "min_per_arm", "available_per_arm", "per_day_per_arm",
                  "review_days")
NEEDS = {
    "outcome_value": ("ad_id", "value"), "booking_price": ("value",), "max_bookings": ("count",),
    "shared_cap": ("value",), "min_confirmed_outcomes": ("count",), "conditional_test": ("ad_id",),
    "creative_condition": ("text",), "project_from_price": (), "no_rollout": (), "test_option": (),
    "min_media_per_arm": ("value",),
}
LARGEST_WINS = ("min_confirmed_outcomes", "min_media_per_arm")


class Rejected(Exception):
    pass


def _normal(text: str) -> str:
    return " ".join(text.translate(QUOTES).lower().split())


def _quoted(quote: str, text: str) -> bool:
    """One unbroken piece, or several that are each copied unchanged and joined."""
    source = _normal(text)
    if _normal(quote) in source:
        return True
    pieces = [_normal(p).rstrip(".") for p in re.split(r"(?<=[.?!;])\s+|\.\.\.|…", quote) if p.strip()]
    return len(pieces) > 1 and all(len(p) >= 8 and p in source for p in pieces)


def _written_numbers(text: str) -> set:
    found = {float(m.replace(",", "")) for m in NUMBER.findall(text)}
    lowered = text.lower()
    found |= {float(n) for word, n in WORDS.items() if re.search(rf"\b{word}\b", lowered)}
    if re.search(r"\ba single\b", lowered):
        found.add(1.0)
    return found


def _date_written(value: str, text: str) -> bool:
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return False
    return value in text or re.search(rf"\b{MONTHS[day.month - 1]}\s+{day.day}\b", text) is not None


def sources(dossier: dict) -> dict:
    """{source_id: (text, limit row or None)}. Only the request and the limits in force can bind."""
    found = {dossier["case_id"]: (dossier["request"]["question"] or "", None)}
    for group in dossier["ad_limits"]:
        row = group["current"]
        found[row["limit_id"]] = (row["reason"] or "", row)
    return found


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check(raw, dossier: dict, known: dict) -> Term:
    if not isinstance(raw, dict):
        raise Rejected("not an object")
    kind, source_id, quote = raw.get("kind"), raw.get("source_id"), raw.get("quote")
    if kind not in KINDS:
        raise Rejected("unknown kind")
    if not isinstance(source_id, str) or source_id not in known:
        raise Rejected("the source is not the question or a limit in force")
    text, row = known[source_id]
    if not isinstance(quote, str) or not quote.strip() or not _quoted(quote, text):
        raise Rejected("the quote is not in the source")

    ad_id, scope_id, ad_ids = raw.get("ad_id"), raw.get("scope_id"), raw.get("ad_ids") or []
    if row is not None:
        for name, stated in (("ad_id", ad_id), ("scope_id", scope_id)):
            if stated not in (None, row[name]):
                raise Rejected(f"{name} does not match the limit's own")
        ad_id, scope_id = row["ad_id"], row["scope_id"]
    ads = client_ads(dossier)
    if ad_id is not None and ad_id not in ads:
        raise Rejected("ad_id is not an ad of this campaign")
    if not isinstance(ad_ids, list) or any(a not in ads for a in ad_ids):
        raise Rejected("ad_ids are not all ads of this campaign")
    if scope_id is not None and scope_id not in {s["scope_id"] for s in dossier["scopes"]}:
        raise Rejected("scope_id is not a scope of this case")

    value, count, fields = raw.get("value"), raw.get("count"), raw.get("fields") or {}
    if value is not None and not (_is_number(value) and value > 0):
        raise Rejected("value must be a number above 0")
    if count is not None and not (type(count) is int and count >= 0):
        raise Rejected("count must be a whole number")
    if not isinstance(fields, dict):
        raise Rejected("fields must be an object")

    present = {"ad_id": ad_id, "value": value, "count": count, "text": raw.get("text")}
    missing = [name for name in NEEDS[kind] if present[name] in (None, "")]
    if missing:
        raise Rejected(f"missing {', '.join(missing)}")
    if kind == "shared_cap" and len(set(ad_ids)) < 2:
        raise Rejected("a shared cap needs two or more ads")
    if kind == "test_option" and not any(_is_number(fields.get(k)) for k in ("arm_price_usd", "total_usd")):
        raise Rejected("a test option needs arm_price_usd or total_usd")

    written = _written_numbers(text)
    stated = [value, count, *(fields.get(name) for name in NUMERIC_FIELDS)]
    for number in stated:
        if number is not None and not (_is_number(number) and float(number) in written):
            raise Rejected(f"the number {number!r} is not written in the source")

    effective_on, as_of = raw.get("effective_on"), dossier["as_of"]
    for label, day in (("effective_on", effective_on), ("start_date", fields.get("start_date"))):
        if day is not None and not (isinstance(day, str) and _date_written(day, text)):
            raise Rejected(f"{label} is not written in the source")
    if effective_on is not None and effective_on > as_of:
        raise Rejected("not yet in effect at as_of")

    if kind == "outcome_value" and len(set(AD_MENTION.findall(text))) > 1:
        if set(AD_MENTION.findall(quote)) != {ad_id}:
            raise Rejected("the source names several ads: the quote must name this ad and no other")

    return Term(kind=kind, source_id=source_id, quote=quote, ad_id=ad_id, ad_ids=tuple(ad_ids), scope_id=scope_id,
                value=value, count=count, effective_on=effective_on,
                text=raw.get("text") if isinstance(raw.get("text"), str) else None, fields=dict(fields))


def _subject(term: Term) -> tuple:
    """Terms with the same subject are versions of one rule."""
    text = _normal(term.text) if term.kind == "creative_condition" and term.text else None
    return (term.kind, term.ad_id, tuple(sorted(term.ad_ids)), term.scope_id, term.fields.get("label"), text)


def _settle(versions: list[Term]) -> Term | None:
    """The version that binds, or None when undated values contradict each other."""
    dated = [t for t in versions if t.effective_on]
    if dated:
        return max(dated, key=lambda t: t.effective_on)
    amounts = {(t.value, t.count) for t in versions}
    if len(amounts) == 1:
        return versions[0]
    kind = versions[0].kind
    if kind in ("outcome_value", "booking_price", "test_option"):
        return None
    pick = max if kind in LARGEST_WINS else min
    return pick(versions, key=lambda t: (t.value or 0, t.count or 0))


def verify(raw_terms, dossier: dict) -> tuple[tuple, tuple]:
    """(accepted terms, rejected [{term, reason}])."""
    known, rejected, groups = sources(dossier), [], {}
    for raw in raw_terms if isinstance(raw_terms, list) else []:
        try:
            term = _check(raw, dossier, known)
        except Rejected as why:
            rejected.append({"term": raw, "reason": str(why)})
            continue
        groups.setdefault(_subject(term), []).append(term)
    accepted = []
    for versions in groups.values():
        binding = _settle(versions)
        if binding is None:
            rejected += [{"term": vars(t).copy(), "reason": "contradicting values with no date"} for t in versions]
        else:
            accepted.append(binding)
    return tuple(accepted), tuple(rejected)
