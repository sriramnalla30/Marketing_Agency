"""The answer may call something missing only when a lookup for it ran and found nothing. Which data an answer calls
missing is read by the model, in any language; whether it may is settled here, from the turn's own tool results."""
from __future__ import annotations

from ..format import join
from .types import ToolResult

# tool -> what it retrieves, in the words the user is told
RETRIEVES = {
    "get_campaign": "the campaign brief", "list_ads": "the ads", "list_placements": "the placements",
    "find_cases": "past decisions", "get_performance": "ad results", "get_ab_tests": "A/B tests",
    "check_guardrail": "guardrail results", "get_limits": "spending limits", "get_video_segments": "video segments",
    "inspect_creative": "the creative itself", "plan_budget": "the budget plan",
    "compare_turns": "the comparison with the earlier plan", "search_catalog": "the catalogue search",
}
# kind of data the answer may call missing -> (its words, the tools that would have retrieved it)
KINDS = {
    "results": ("ad results", ("get_performance", "get_ab_tests", "plan_budget", "compare_turns")),
    "tests": ("A/B tests", ("get_ab_tests",)),
    "guardrail": ("guardrail results", ("check_guardrail", "plan_budget")),
    "limits": ("spending limits", ("get_limits", "plan_budget")),
    "segments": ("video segments", ("get_video_segments",)),
    "ads": ("the ads", ("list_ads", "inspect_creative")),
    "placements": ("the placements", ("list_placements",)),
    "decisions": ("past decisions", ("find_cases",)),
    "competitor": ("competitor ads' results", ()),  # only a look at the competitors' ads shows what they come with
    "entry": ("that campaign, ad or decision", ()),  # only two searches that found nothing show that (verify)
}
# These list what they found, so no rows means nothing was there. The others answer with facts alone.
LISTING = {"list_ads", "list_placements", "find_cases", "search_catalog", "get_performance", "get_ab_tests",
           "check_guardrail", "get_limits", "get_video_segments"}


def backed_by(name: str, arguments: dict, result: ToolResult) -> set[str]:
    """The kinds of data this call shows may be called missing: it ran, and came back empty or holding a figure the
    data does not have."""
    if result.missing:
        return {"entry"}
    if result.error or name not in RETRIEVES:
        return set()
    empty = not (result.rows if name in LISTING else result.facts)
    found = {kind for kind, (_, tools) in KINDS.items() if name in tools} \
        if empty or any(fact.status == "unavailable" for fact in result.facts) else set()
    if name == "list_ads" and arguments.get("include_peers"):
        found.add("competitor")  # a competitor's ad is on record with its copy and no results
    return found


def read_by(name: str, result: ToolResult) -> set[str]:
    """The words of the kinds of data this call came back with. They were retrieved, so they are never said not to
    have been."""
    if result.error or not (result.rows if name in LISTING else result.facts):
        return set()
    return {words for words, tools in KINDS.values() if name in tools}


def unbacked(claimed, backed: set) -> list[str]:
    """The words of the kinds called missing that no lookup stands behind."""
    return [KINDS[kind][0] for kind in dict.fromkeys(k for k in claimed if isinstance(k, str) and k in KINDS)
            if kind not in backed]


def words(tool_names) -> str:
    return join(dict.fromkeys(RETRIEVES[name] for name in tool_names))
