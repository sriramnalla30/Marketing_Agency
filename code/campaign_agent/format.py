"""How dates, money and names are written, so a label, an excerpt and an answer read the same way."""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
FORMAT_WORDS = {"video": "Video", "image": "Image", "text": "Text"}


def cents(usd: float | None) -> int | None:
    """Dataset dollars as integer cents, through Decimal so that 0.1 + 0.2 never shows up in a label."""
    if usd is None:
        return None
    return int((Decimal(str(usd)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def money(value_cents: int) -> str:
    sign, (dollars, rest) = "-" if value_cents < 0 else "", divmod(abs(value_cents), 100)
    return f"{sign}${dollars:,}.{rest:02d}" if rest else f"{sign}${dollars:,}"


def day(iso: str) -> str:
    value = date.fromisoformat(iso)
    return f"{MONTHS[value.month - 1]} {value.day}, {value.year}"


def ad_label(ad_id: str, format: str) -> str:
    return f"{FORMAT_WORDS.get(format, 'Ad')} {ad_id}"


def metric_words(name: str) -> str:
    return name.replace("_", " ")


def join(names, last: str = "and") -> str:
    names = list(names)
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} {last} {names[-1]}"
