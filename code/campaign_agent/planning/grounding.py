"""No number in a model's text is written unless the model was shown it."""
from __future__ import annotations

import json
import re

# Timestamps and dates are matched whole; a digit glued to a word belongs to an ID or a name ("ad_13", "7-day").
TIME = re.compile(r"(?<![\w:])\d{1,2}:\d{2}(?:\.\d+)?")
DATE = re.compile(r"(?<![\w\-])(\d{4})-(\d{2})-(\d{2})(?![\w\-])")
NOT_IN_A_NAME = r"(?<![\w.])(?<![A-Za-z_]-)"
NUMBER = re.compile(NOT_IN_A_NAME + r"(\$?)(\d(?:[\d,]*\d)?(?:\.\d+)?)(%?)(?!\w|-[A-Za-z]|[.,]\d)")
# A ratio or a difference ("3x", "$5k", "45pp") is only allowed exactly as the input writes it.
SCALED = re.compile(NOT_IN_A_NAME + r"\$?(\d[\d,]*(?:\.\d+)?(?:pp|bps|x|k|m))(?!\w)", re.IGNORECASE)
COUNTING = {0.0, 1.0, 2.0}  # "both of the 2 arms"; never a price or a rate
SPACED_ID = re.compile(r"\b(ad|scope|delivery)s? (\d+)\b(?![.,]\d)", re.IGNORECASE)  # "ad 12" for "ad_12"
PRICE_NAME = re.compile(r"(\$\d[\d,]*(?:\.\d+)?)-(?=[A-Za-z])")  # "$25-per-arm": money is checked, hyphen or not
RATE_UNIT = re.compile(r"\bper[ -]100\b(?![.,]\d)", re.IGNORECASE)
# "40-percent", "3-fold": a number with its unit joined on is still a claim.
JOINED_UNIT = re.compile(NOT_IN_A_NAME + r"(\d[\d,]*(?:\.\d+)?)-?(?:percent|pct|fold|points?)\b", re.IGNORECASE)
# A timestamp's seconds back a number only where the text says seconds.
SECONDS_AFTER = re.compile(r"(?:\s*(?:-|–|to|and)\s*\d+(?:\.\d+)?)?\s*(?:s|secs?|seconds?)\b", re.IGNORECASE)
SECOND_BEFORE = re.compile(r"\bseconds?\s+$", re.IGNORECASE)


def ungrounded(texts, payload) -> list[str]:
    """The timestamps and numbers in `texts` that appear nowhere in `payload`."""
    shown = PRICE_NAME.sub(r"\1 ", json.dumps(payload, ensure_ascii=False))
    known = {float(n.replace(",", "")) for _, n, _ in NUMBER.findall(DATE.sub(" ", TIME.sub(" ", shown)))}
    known |= {float(part) for year, _, day in DATE.findall(shown) for part in (year, day)}
    known |= {float(n.replace(",", "")) for n in JOINED_UNIT.findall(shown)}
    seconds = {int(minutes) * 60 + float(rest) for minutes, rest in (t.split(":") for t in TIME.findall(shown))}
    missing = []
    for text in texts:
        text = SPACED_ID.sub(lambda m: "" if re.search(rf"(?<!\w){m[1].lower()}_0*{int(m[2])}(?!\w)", shown) else m[0],
                             RATE_UNIT.sub("", text))
        text = PRICE_NAME.sub(r"\1 ", text)
        missing += [stamp for stamp in TIME.findall(text) if stamp not in shown]
        rest = TIME.sub(" ", text)
        missing += [found.group(0) for found in DATE.finditer(rest) if found.group(0) not in shown]
        rest = DATE.sub(" ", rest)
        missing += [token for token in SCALED.findall(rest)
                    if not re.search(rf"(?<![\w.]){re.escape(token)}(?!\w)", shown, re.IGNORECASE)]
        missing += [n for n in JOINED_UNIT.findall(rest) if float(n.replace(",", "")) not in known]
        for found in NUMBER.finditer(rest):
            dollar, number, percent = found.groups()
            value, plain = float(number.replace(",", "")), not (dollar or percent)
            if value in known or (value in COUNTING and plain):
                continue
            timed = SECONDS_AFTER.match(rest, found.end()) or SECOND_BEFORE.search(rest[:found.start()])
            if not (plain and value in seconds and timed):
                missing.append(number)
    return missing
