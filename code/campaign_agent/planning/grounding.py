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
SPACED_ID = re.compile(r"\b(ad|scope|delivery)s? (\d+)\b", re.IGNORECASE)  # "ad 12" for "ad_12"
PRICE_NAME = re.compile(r"(\$\d[\d,]*(?:\.\d+)?)-(?=[A-Za-z])")  # "$25-per-arm": money is checked, hyphen or not
RATE_UNIT = re.compile(r"\bper[ -]100\b", re.IGNORECASE)


def ungrounded(texts, payload) -> list[str]:
    """The timestamps and numbers in `texts` that appear nowhere in `payload`."""
    shown = PRICE_NAME.sub(r"\1 ", json.dumps(payload, ensure_ascii=False))
    known = {float(n.replace(",", "")) for _, n, _ in NUMBER.findall(DATE.sub(" ", TIME.sub(" ", shown)))}
    known |= {float(part) for year, _, day in DATE.findall(shown) for part in (year, day)}
    known |= {int(minutes) * 60 + float(seconds) for minutes, seconds in (t.split(":") for t in TIME.findall(shown))}
    missing = []
    for text in texts:
        text = SPACED_ID.sub(lambda m: "" if f"{m[1].lower()}_{m[2]}" in shown else m[0], RATE_UNIT.sub("", text))
        text = PRICE_NAME.sub(r"\1 ", text)
        missing += [stamp for stamp in TIME.findall(text) if stamp not in shown]
        rest = TIME.sub(" ", text)
        missing += [found.group(0) for found in DATE.finditer(rest) if found.group(0) not in shown]
        rest = DATE.sub(" ", rest)
        missing += [token for token in SCALED.findall(rest)
                    if not re.search(rf"(?<![\w.]){re.escape(token)}(?!\w)", shown, re.IGNORECASE)]
        for dollar, number, percent in NUMBER.findall(rest):
            value = float(number.replace(",", ""))
            if value not in known and not (value in COUNTING and not dollar and not percent):
                missing.append(number)
    return missing
