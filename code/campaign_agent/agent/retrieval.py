"""Finding a campaign, a decision or an ad from what is said about it, not only from its name.

Whole texts are compared by the words they share, and figures and dates are compared exactly; what something means is
judged by the model (meaning.py). No word is listed anywhere and no rule reads a sentence."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from ..data.store import id_number
from ..format import day, money

CARDS_UP_TO = 100  # beyond this many campaigns the cards are searched, not listed in the prompt
RECORDED = 0.9  # the words are the recorded question, give or take a little
CLEAR, AHEAD = 0.5, 0.15  # or they are this close to one question and this far ahead of every other
TIE = 0.001  # identical questions score the same
EXAMPLES = 2
# The briefs are dataset documents with one fixed layout.
BRIEF_FIELD = re.compile(r"^- \*\*([^*]+)\*\*\s*(.*)$", re.MULTILINE)
USD = re.compile(r"USD\s*([\d,]+(?:\.\d+)?)")


def brief_of(store, campaign_id: str, trace: list | None = None) -> dict:
    """The named fields of a campaign's brief, and "goal": what the campaign is about."""
    text = store.brief(campaign_id, trace)["text"]
    fields = {name.strip(): value.strip() for name, value in BRIEF_FIELD.findall(text)}
    fields["goal"] = " ".join(text.split("## What the campaign is about", 1)[-1].split("##", 1)[0].split())
    return fields


def usd_cents(text: str) -> int | None:
    found = USD.search(text or "")
    return int(round(float(found.group(1).replace(",", "")) * 100)) if found else None


def _cut(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else f"{text[:limit - 3]}..."


# ---- cards ----------------------------------------------------------------------

@dataclass(frozen=True)
class Card:
    campaign_id: str
    brand: str
    goal: str
    counts: str  # the qualifying outcome
    metric: str
    places: tuple
    budget: str
    deadline_rule: str
    events: tuple
    examples: tuple  # questions asked before

    def text(self) -> str:
        """What the campaign is, for the word search."""
        return " ".join((self.brand, self.goal, self.counts, self.metric, *self.places, *self.events, *self.examples))

    def lines(self) -> str:
        asked = " / ".join(f'"{_cut(q, 130)}"' for q in self.examples)
        return (f"{self.campaign_id} | {self.brand}\n"
                f"  goal: {_cut(self.goal, 220)}\n"
                f"  counts: {_cut(self.counts, 220)}\n"
                f"  primary metric: {_cut(self.metric, 120)}\n"
                f"  success event: {', '.join(self.events)}\n"
                f"  places: {', '.join(self.places)} | total budget: {self.budget} | deadline: {self.deadline_rule}\n"
                f"  asked before: {asked}")


def build_cards(store, catalog) -> tuple[Card, ...]:
    found = []
    for row in sorted(catalog.brands(), key=lambda r: id_number(r["campaign_id"])):
        campaign_id = row["campaign_id"]
        fields, scenarios = brief_of(store, campaign_id), catalog.scenarios_of(campaign_id)
        cents = usd_cents(fields.get("Total budget"))
        found.append(Card(
            campaign_id=campaign_id, brand=row["brand"], goal=fields["goal"],
            counts=fields.get("Qualifying outcome", ""), metric=fields.get("Primary metric", ""),
            places=tuple(sorted({s.region for c in scenarios for s in c.scopes})),
            budget="not stated" if cents is None else money(cents),
            deadline_rule=fields.get("Decision deadline", "not stated"),
            events=tuple(dict.fromkeys(c.success_event for c in scenarios)),
            examples=tuple(dict.fromkeys(c.question for c in scenarios if c.question))[:EXAMPLES]))
    return tuple(found)


def cards_prompt(cards) -> str:
    if len(cards) > CARDS_UP_TO:
        return f"There are {len(cards)} campaigns, too many to list here: find one with search_catalog."
    return "\n".join(card.lines() for card in cards)


# ---- word similarity ------------------------------------------------------------

def tokens(text: str) -> list[str]:
    return "".join(ch if ch.isalnum() else " " for ch in (text or "").casefold()).split()


class TextIndex:
    """How alike the words of two texts are (TF-IDF cosine): 1.0 for the same words, 0.0 for none shared."""

    def __init__(self, documents: dict):
        counted = {key: Counter(tokens(text)) for key, text in documents.items()}
        self._seen = Counter(word for words in counted.values() for word in words)
        self._total = len(counted)
        self._vectors = {key: self._vector(words) for key, words in counted.items()}

    def _vector(self, counted: Counter) -> dict:
        weights = {word: (1 + math.log(n)) * math.log((self._total + 1) / (self._seen.get(word, 0) + 0.5))
                   for word, n in counted.items()}
        size = math.sqrt(sum(v * v for v in weights.values())) or 1.0
        return {word: v / size for word, v in weights.items()}

    def scores(self, *texts: str) -> dict:
        """The best score of any of the texts, per document."""
        wanted = [self._vector(Counter(tokens(text))) for text in texts if text]
        return {key: round(max((sum(v * vector.get(word, 0.0) for word, v in one.items()) for one in wanted),
                               default=0.0), 4)
                for key, vector in self._vectors.items()}


# ---- decisions --------------------------------------------------------------------

@dataclass(frozen=True)
class Match:
    case_id: str
    score: float  # of the words
    matched: tuple  # what agreed: "wording", "budget $130" ...


def _agreed(scenario, figures: dict) -> list[str]:
    """The stated figures and dates this decision holds exactly."""
    found = []
    budget = figures.get("budget_cents")
    if budget is not None and scenario.budget_cents == budget:
        found.append(f"budget {money(budget)}")
    for name, label in (("as_of", "decided"), ("deadline", "deadline")):
        if figures.get(name) and getattr(scenario, name) == figures[name]:
            found.append(f"{label} {day(figures[name])}")
    limit = figures.get("limit_pct")
    if limit is not None and scenario.limit_pct == limit:
        found.append(f"limit {limit:g}%")
    minimum = figures.get("min_confirmed_outcomes")
    if minimum is not None and str(minimum) in tokens(scenario.question):
        found.append(f"minimum of {minimum}")
    return found


class SearchIndex:
    def __init__(self, store, catalog):
        self.catalog = catalog
        self.cards = build_cards(store, catalog)
        self.questions = TextIndex({case_id: s.question for case_id, s in catalog.scenarios.items()})
        self.campaigns = TextIndex({card.campaign_id: card.text() for card in self.cards})
        self.ads = TextIndex({ad.ad_id: f"{ad.brand} {ad.format} {ad.ad_copy} {ad.cta}" for ad in catalog.ads.values()})

    def cases(self, *said: str, campaigns=None, figures: dict | None = None) -> list[Match]:
        """Decisions ranked by the words of their recorded question, then by the figures that agree."""
        found = []
        for case_id, score in self.questions.scores(*said).items():
            scenario = self.catalog.scenarios[case_id]
            if campaigns and scenario.campaign_id not in campaigns:
                continue
            agreed = _agreed(scenario, figures or {})
            if score >= CLEAR or (score > 0 and agreed):
                agreed = ["wording", *agreed]
            if score > 0 or agreed:
                found.append(Match(case_id, score, tuple(agreed)))
        return sorted(found, key=lambda m: (-m.score, -len(m.matched), id_number(m.case_id)))

    def clear(self, ranked: list[Match]) -> tuple:
        """The decisions the words clearly are: every one whose recorded question scores the top, or nothing."""
        if not ranked:
            return ()
        best = ranked[0].score
        top = [m for m in ranked if m.score >= best - TIE]
        next_best = next((m.score for m in ranked if m.score < best - TIE), 0.0)
        if best < RECORDED and not (best >= CLEAR and best - next_best >= AHEAD):
            return ()
        return tuple(sorted((m.case_id for m in top), key=id_number))

    def recorded(self, said: str) -> tuple:
        """The decisions whose recorded question these words are, or nearly are."""
        ranked = self.cases(said)
        return self.clear(ranked) if ranked and ranked[0].score >= RECORDED else ()


def index_of(store, catalog) -> SearchIndex:
    """Built once per catalog: at its first use, which is the first turn of the server."""
    found = getattr(catalog, "_search_index", None)
    if found is None:
        found = catalog._search_index = SearchIndex(store, catalog)
    return found
