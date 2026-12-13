"""No number in a model's text is written unless the model was shown it."""
from __future__ import annotations

import json
import re

# Timestamps and dates are matched whole; a digit glued to a word or hyphen belongs to an ID or a name.
TIME = re.compile(r"(?<![\w:])\d{1,2}:\d{2}(?:\.\d+)?")
DATE = re.compile(r"(?<![\w\-])(\d{4})-(\d{2})-(\d{2})(?![\w\-])")
NUMBER = re.compile(r"(?<![\w.\-])(\$?)(\d[\d,]*(?:\.\d+)?)(%?)(?![\w\-])")
COUNTING = {0.0, 1.0, 2.0}  # "both of the 2 arms"; never a price or a rate


def ungrounded(texts, payload) -> list[str]:
    """The timestamps and numbers in `texts` that appear nowhere in `payload`."""
    shown = json.dumps(payload, ensure_ascii=False)
    known = {float(n.replace(",", "")) for _, n, _ in NUMBER.findall(DATE.sub(" ", TIME.sub(" ", shown)))}
    known |= {float(part) for year, _, day in DATE.findall(shown) for part in (year, day)}
    missing = []
    for text in texts:
        missing += [stamp for stamp in TIME.findall(text) if stamp not in shown]
        rest = TIME.sub(" ", text)
        missing += [found.group(0) for found in DATE.finditer(rest) if found.group(0) not in shown]
        for dollar, number, percent in NUMBER.findall(DATE.sub(" ", rest)):
            value = float(number.replace(",", ""))
            if value not in known and not (value in COUNTING and not dollar and not percent):
                missing.append(number)
    return missing
