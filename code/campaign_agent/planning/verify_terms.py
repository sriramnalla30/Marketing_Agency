"""A model reads the rules; code accepts only what the source text really says."""
from __future__ import annotations

import re
from datetime import date

from .spec import client_ads
from .terms import KINDS, Term

# "the top 76% of its height": how much of the artwork a booking note clears, counted from the top.
CROP = re.compile(r"\btop (\d{1,2}(?:\.\d+)?)\s?(?:%|percent) of (?:its|the)\b[^.;]{0,60}?"
                  r"\b(?:height|photo|image|picture|artwork|creative|frame)\b", re.IGNORECASE)
# A number on its own: digits inside IDs such as ad_09 or dates such as 2026-12-15 do not count.
NUMBER = re.compile(r"(?<![\w.\-])\$?(\d[\d,]*(?:\.\d+)?)(?!\w|-\d|[.,]\d)")
WORDS = {word: n for n, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
AD_MENTION = re.compile(r"\bad_\d+\b")
QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
NUMERIC_FIELDS = ("total_usd", "arm_price_usd", "fee_usd", "arms", "min_per_arm", "available_per_arm", "per_day_per_arm",
                  "review_days")
SLOT_FIELDS = ("label", "start_date", *NUMERIC_FIELDS)  # a test slot's fields, sometimes written beside the term
SCHEDULE_FIELDS = ("start_date", "review_days")  # a term may give only the dates the slots share
# Words that date a rule. "starting <day>" is left out: it usually describes the slot being booked.
DAY = rf"(\d{{4}}-\d{{2}}-\d{{2}}|(?:{'|'.join(MONTHS)})\s+\d{{1,2}})"
RULE_DATE = re.compile(rf"(?:\beffective(?:\s+(?:on|from))?|\bas of|^\s*from)\s+{DAY}\b", re.IGNORECASE)
MONTH_DAY = re.compile(rf"\b(?:{'|'.join(MONTHS)})\s+\d{{1,2}}\b")
# Kinds that can only take something away. One that is refused must not be read as if it were never written.
RESTRICTIVE_KINDS = ("creative_condition", "conditional_test", "shared_cap", "max_bookings", "min_confirmed_outcomes",
                     "min_media_per_arm", "no_rollout")
NOT_A_MISREADING = ("superseded by", "not yet in effect", "contradicting values")
DATED_KINDS = ("outcome_value", "booking_price", "shared_cap", "max_bookings", "min_confirmed_outcomes",
               "min_media_per_arm", "no_rollout")
# A rule of the question binds one ad or scope only when the quote names it.
PLAN_WIDE_KINDS = ("max_bookings", "no_rollout", "min_confirmed_outcomes")
LIMIT_KINDS = ("max_bookings", "shared_cap", "min_confirmed_outcomes", "min_media_per_arm")
SHORTEST_QUOTE = 8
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


def _sentences(text: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.?!;])\s+|\.\.\.|…", text) if p.strip()]


def _whole_words(piece: str, source: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(piece)}(?!\w)", source) is not None


def _quoted(quote: str, text: str) -> bool:
    """One unbroken piece, or several that are each copied unchanged and joined. Whole words only."""
    source, whole = _normal(text), _normal(quote)
    if len(whole.strip(" .,;:!?")) < SHORTEST_QUOTE:
        return False
    if _whole_words(whole, source):
        return True
    pieces = [_normal(p).rstrip(".") for p in _sentences(quote)]
    return len(pieces) > 1 and all(len(p) >= SHORTEST_QUOTE and _whole_words(p, source) for p in pieces)


def _holding(quote: str, text: str) -> list[str]:
    """The source sentences the quote was taken from."""
    pieces = [_normal(p).rstrip(".") for p in _sentences(quote)]
    return [s for s in _sentences(text) if any(p in _normal(s) or _normal(s).rstrip(".") in p for p in pieces)]


def _written_numbers(text: str) -> set:
    found = {float(m.replace(",", "")) for m in NUMBER.findall(text)}
    lowered = text.lower()
    found |= {float(n) for word, n in WORDS.items() if re.search(rf"\b{word}\b", lowered)}
    if re.search(r"\ba single\b", lowered):
        found.add(1.0)
    return found


def _resolve(word: str, as_of: str) -> str | None:
    """An ISO date, or "Month day" taken in the year that puts it closest to as_of."""
    try:
        if word[0].isdigit():
            return date.fromisoformat(word).isoformat()
        month, day = word.split()
        number, today = MONTHS.index(month.title()) + 1, date.fromisoformat(as_of)
        options = [date(today.year + shift, number, int(day)) for shift in (-1, 0, 1)]
    except ValueError:
        return None
    return min(options, key=lambda option: abs(option - today)).isoformat()


def date_written(value: str, text: str, as_of: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return value in text or any(_resolve(found, as_of) == value for found in MONTH_DAY.findall(text))


def _stated_date(quote: str, text: str, as_of: str) -> str | None:
    """The one date the quoted sentences give the rule, whatever the model said."""
    found = {_resolve(m, as_of) for sentence in _holding(quote, text) for m in RULE_DATE.findall(sentence)}
    found.discard(None)
    return found.pop() if len(found) == 1 else None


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
    if not isinstance(kind, str) or kind not in KINDS:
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
    if ad_id is not None and not (isinstance(ad_id, str) and ad_id in ads):
        raise Rejected("ad_id is not an ad of this campaign")
    if not isinstance(ad_ids, list) or any(not isinstance(a, str) or a not in ads for a in ad_ids):
        raise Rejected("ad_ids are not all ads of this campaign")
    if scope_id is not None and not (isinstance(scope_id, str) and scope_id in {s["scope_id"] for s in dossier["scopes"]}):
        raise Rejected("scope_id is not a scope of this case")
    if row is None and kind in PLAN_WIDE_KINDS:
        ad_id = ad_id if ad_id and ad_id in AD_MENTION.findall(quote) else None
        scope_id = scope_id if scope_id and scope_id in quote else None

    value, count, fields = raw.get("value"), raw.get("count"), raw.get("fields") or {}
    if kind == "test_option" and isinstance(fields, dict):
        fields = {**{k: raw[k] for k in SLOT_FIELDS if raw.get(k) is not None}, **fields}
    if value is not None and not (_is_number(value) and value > 0):
        raise Rejected("value must be a number above 0")
    if count is not None and not (type(count) is int and count >= 0):
        raise Rejected("count must be a whole number")
    if not isinstance(fields, dict) or not isinstance(fields.get("label"), (str, type(None))):
        raise Rejected("fields must be an object with a text label")

    present = {"ad_id": ad_id, "value": value, "count": count, "text": raw.get("text")}
    missing = [name for name in NEEDS[kind] if present[name] in (None, "")]
    if missing:
        raise Rejected(f"missing {', '.join(missing)}")
    if kind == "shared_cap" and len(set(ad_ids)) < 2:
        raise Rejected("a shared cap needs two or more ads")
    priced = any(_is_number(fields.get(k)) for k in ("arm_price_usd", "total_usd"))
    dated = any(fields.get(k) is not None for k in SCHEDULE_FIELDS)
    if kind == "test_option" and not priced and (not dated or set(fields) - set(SCHEDULE_FIELDS)):
        raise Rejected("a test option needs arm_price_usd or total_usd")
    keep = fields.get("keep_top_pct")
    stated_crop = CROP.search(quote) if kind == "creative_condition" and keep is None else None
    if stated_crop:  # the reading left the field out; the picture must still be cut before anyone looks at it
        keep = float(stated_crop.group(1))
        keep = int(keep) if keep.is_integer() else keep
        fields = {**fields, "keep_top_pct": keep}
    if keep is not None and not (_is_number(keep) and 0 < keep < 100):
        raise Rejected("keep_top_pct must be a number between 0 and 100")

    written = _written_numbers(text)
    stated = [value, count, keep, *(fields.get(name) for name in NUMERIC_FIELDS
                                    if not (name == "arms" and fields.get(name) == 2))]  # an A/B test has two
    for number in stated:
        if number is not None and not (_is_number(number) and float(number) in written):
            raise Rejected(f"the number {number!r} is not written in the source")

    quoted = _written_numbers(quote)
    if any(number is not None and float(number) not in quoted for number in (value, count)):
        raise Rejected("the number is not in the quote")

    effective_on, as_of = raw.get("effective_on"), dossier["as_of"]
    for label, day in (("effective_on", effective_on), ("start_date", fields.get("start_date"))):
        if day is not None and not (isinstance(day, str) and date_written(day, text, as_of)):
            raise Rejected(f"{label} is not written in the source")
    if kind in DATED_KINDS:  # the sentence's own date beats an omitted or misplaced one
        effective_on = _stated_date(quote, text, as_of) or effective_on
    if effective_on is not None and effective_on > as_of:
        raise Rejected("not yet in effect at as_of")

    if row is None and ad_id and kind in ("outcome_value", "booking_price"):
        named = {a for sentence in _holding(quote, text) for a in AD_MENTION.findall(sentence)}
        if named and ad_id not in named:
            raise Rejected("the source names several ads: the quoted sentence names another one")
    if kind == "outcome_value" and len(set(AD_MENTION.findall(text))) > 1:
        if set(AD_MENTION.findall(quote)) != {ad_id}:
            raise Rejected("the source names several ads: the quote must name this ad and no other")

    return Term(kind=kind, source_id=source_id, quote=quote, ad_id=ad_id, ad_ids=tuple(ad_ids), scope_id=scope_id,
                value=value, count=count, effective_on=effective_on,
                text=raw.get("text") if isinstance(raw.get("text"), str) else None, fields=dict(fields))


def _amount(term: Term) -> tuple:
    """What a version says, to tell a repeat from a change."""
    stated = tuple((k, term.fields[k]) for k in (*NUMERIC_FIELDS, "start_date") if term.fields.get(k) is not None)
    return (term.value, term.count, stated)


def _subject(term: Term) -> tuple:
    """Terms with the same subject are versions of one rule."""
    if term.kind == "project_from_price":
        return (term.kind,)
    if term.kind == "shared_cap":
        return (term.kind, tuple(sorted(set(term.ad_ids))))
    if term.kind == "test_option":
        label = term.fields.get("label")
        return (term.kind, _normal(label) if label else _amount(term))
    if term.kind == "creative_condition":
        return (term.kind, term.ad_id, term.scope_id, _normal(term.text or ""))
    return (term.kind, term.ad_id, term.scope_id)


def _settle(versions: list[Term]) -> Term | None:
    """The version that binds, or None when the sources contradict each other and nothing says which is newer."""
    dated = [t for t in versions if t.effective_on]
    pool = versions
    if dated:
        latest = max(t.effective_on for t in dated)
        pool = [t for t in versions if t.effective_on in (latest, None)]
    stamped = [t for t in pool if t.effective_on]
    if len({_amount(t) for t in pool}) == 1:
        return (stamped or pool)[0]
    kind = versions[0].kind
    if kind in LIMIT_KINDS:  # an undated version may be the current one: keep the stricter
        pick = max if kind in LARGEST_WINS else min
        return pick(pool, key=lambda t: (t.value or 0, t.count or 0))
    return stamped[0] if len({_amount(t) for t in stamped}) == 1 else None


def unread_rules(rejected, terms, dossier: dict) -> tuple:
    """Restrictive rules that were refused and never read correctly: [{kind, source_id, ad_id, scope_id, reason}].
    A rule of a booking note carries that booking's ad and scope."""
    known = sources(dossier)
    read = {(t.kind, t.source_id) for t in terms}
    found: dict = {}
    for refusal in rejected:
        term, reason = refusal["term"], refusal["reason"]
        if not isinstance(term, dict) or reason.startswith(NOT_A_MISREADING):
            continue
        kind, source_id = term.get("kind"), term.get("source_id")
        if kind not in RESTRICTIVE_KINDS or (kind, str(source_id)) in read:
            continue
        _, row = known.get(str(source_id), ("", None))
        found.setdefault((kind, str(source_id)), {
            "kind": kind, "source_id": str(source_id), "reason": reason,
            "ad_id": row["ad_id"] if row else None, "scope_id": row["scope_id"] if row else None})
    return tuple(found.values())


def verify(raw_terms, dossier: dict) -> tuple[tuple, tuple]:
    """(accepted terms, rejected [{term, reason}]). Nothing the model stated is dropped without a record."""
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
            continue
        accepted.append(binding)
        rejected += [{"term": vars(t).copy(), "reason": "superseded by a later or stricter version"}
                     for t in versions if _amount(t) != _amount(binding)]
    return tuple(accepted), tuple(rejected)
