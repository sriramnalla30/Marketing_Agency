"""Every number in the written answer must come from a fact. This reads the model's words, never the user's."""
from __future__ import annotations

import re
from itertools import permutations

CITATION = re.compile(r"\[\s*F\d+(?:\s*,\s*F?\d+)*\s*\]")
DIGITS = re.compile(r"\d+")
# "ad_13" and "ad13" are names. "ad 13" is too, unless a unit follows: then it is an amount after the word "ad".
RECORD_ID = re.compile(r"\b(?:ad|case|scope|delivery|campaign|ab-test|video-segment|ad-limit|outcome-report|"
                       r"secondary-report|arm)(?:[_-]?|[ ](?![\d,.]+\s*(?:%|(?:dollars?|usd|cents?|percent)\b)))\d+\b",
                       re.IGNORECASE)
CURRENCY = re.compile(r"(?<![A-Za-z])(USD|US|EUR|GBP|INR|JPY|CNY|RS)(?=\.?\d)", re.IGNORECASE)
# Only Latin letters glued to digits make them part of a name: CJK and other scripts write no space before a figure.
NUMBER = re.compile(r"(?<![A-Za-z0-9_.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![A-Za-z0-9_.])\d+(?:\.\d+)?")
MONEY_UNITS = ("usd_cents", "usd_cents_per_outcome")
PAIRS_LIMIT = 40  # differences and ratios are only worked out among this many values of one unit


def numbers(text: str) -> list[float]:
    """The figures written in a text. Record IDs and fact citations are names, not figures."""
    text = CURRENCY.sub(r"\1 ", RECORD_ID.sub(" ", CITATION.sub(" ", text or "")))
    return [round(float(found.replace(",", "")), 2) for found in NUMBER.findall(text)]


def _value(fact) -> float | None:
    if isinstance(fact.value, bool) or not isinstance(fact.value, (int, float)):
        return None
    return fact.value / 100 if fact.unit in MONEY_UNITS else float(fact.value)


def allowed(facts, said: tuple = ()) -> set[float]:
    """Figures an answer may hold: those of the facts and their workings, those already in `said` (the question, the
    context), and the difference or ratio of two facts of one unit. Sums are not allowed: with a few small counts
    almost any figure is the sum of two of them."""
    found = {100.0}
    by_unit: dict = {}
    for fact in facts:
        missing = fact.value is None and fact.status == "unavailable"  # its label repeats what the model looked up
        for text in (fact.display, "" if missing else fact.label, fact.formula,
                     fact.value if isinstance(fact.value, str) else ""):
            found.update(numbers(text))
        value = _value(fact)
        if value is not None:
            found.add(round(value, 2))
            by_unit.setdefault("money" if fact.unit in MONEY_UNITS else fact.unit, []).append(value)
    for text in said:
        found.update(numbers(text))
    for unit, values in by_unit.items():
        for a, b in permutations(dict.fromkeys(values[:PAIRS_LIMIT]), 2):
            found.add(round(abs(a - b), 2))
            if b and unit != "count":
                found.update((round(a / b, 2), round(a / b, 1), round(100 * abs(a - b) / abs(b), 0),
                              round(100 * a / b, 0)))
    return found


def unsupported(texts, facts, said: tuple = ()) -> list[str]:
    """The figures of the texts that nothing supports, as written."""
    fine = allowed(facts, said)
    return [f"{n:g}" for text in texts for n in numbers(text) if n not in fine]


def proven_absent(methods: dict) -> bool:
    """"Not in the data" needs two different searches that both ran and both found nothing. `methods`: search name ->
    what it found, or None where it did not run."""
    found = list(methods.values())
    return len(found) >= 2 and all(result is not None and not result for result in found)


def known_citations(text: str, facts) -> str:
    """Drop references to facts that do not exist."""
    ids = {f.id for f in facts}

    def keep(match) -> str:
        found = [f"F{n}" for n in re.findall(r"\d+", match.group()) if f"F{n}" in ids]
        return f"[{', '.join(found)}]" if found else ""

    return " ".join(CITATION.sub(keep, text).split())
