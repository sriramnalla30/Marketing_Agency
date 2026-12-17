"""The fifteen tools the model may call: typed arguments in, facts out. `run_tool` is the only door."""
from __future__ import annotations

import json
import time
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ...application.contracts import ToolStep
from ...format import join
from ...llm.client import FatalLLMError
from ..types import Tool, ToolContext, ToolResult
from . import creative, entities, guardrails, inventory, performance, planning, search
from .common import ToolError, name_key, place_name, places

SCHEMA_FILE = Path(__file__).resolve().parents[1] / "tools.json"
ASK = "ask_user"


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResolveArgs(Args):
    text: str = Field(min_length=1, max_length=200)
    kind: Literal["brand", "campaign", "region", "ad", "case", "platform", "any"] = "any"
    campaign_id: str | None = None


class CampaignArgs(Args):
    campaign_id: str | None = None


class ListAdsArgs(Args):
    campaign_id: str
    include_peers: bool = False
    formats: list[str] | None = None
    region: str | None = None
    case_id: str | None = None


class PlacementArgs(Args):
    campaign_id: str
    region: str | None = None
    platform: str | None = None
    case_id: str | None = None
    eligible_only: bool = False


class SearchArgs(Args):
    text: str | None = Field(None, max_length=2000)
    kind: Literal["campaign", "case", "ad"] = "case"
    campaign_id: str | None = None
    region: str | None = None
    budget_usd: float | None = Field(None, ge=0, le=1_000_000, allow_inf_nan=False)
    min_confirmed_outcomes: int | None = Field(None, ge=1, le=100_000)
    as_of: str | None = None
    deadline: str | None = None
    secondary_limit_pct: float | None = Field(None, ge=0, le=100, allow_inf_nan=False)


class FindCasesArgs(Args):
    campaign_id: str | None = None
    question: str | None = Field(None, max_length=2000)
    region: str | None = None
    as_of_from: str | None = None
    as_of_to: str | None = None
    objective: Literal["cost_per_outcome", "net_value", "max_confirmed_outcomes"] | None = None
    has_completed_ab_test: bool | None = None
    limit: int = Field(10, ge=1, le=20)


class PerformanceArgs(Args):
    campaign_id: str
    case_id: str | None = None
    ad_ids: list[str] | None = None
    delivery_ids: list[str] | None = None
    region: str | None = None
    as_of: str | None = None
    metrics: list[str] | None = None
    group_by: list[str] | None = None
    pool_across_cases: bool = False


class TestArgs(Args):
    campaign_id: str
    region: str | None = None
    case_id: str | None = None
    as_of: str | None = None
    status: Literal["completed", "any"] = "completed"


class GuardrailArgs(Args):
    case_id: str | None = None
    campaign_id: str | None = None
    pool_across_cases: bool = False
    ad_ids: list[str] | None = None
    region: str | None = None
    limit_pct: float | None = Field(None, ge=0, le=100, allow_inf_nan=False)
    as_of: str | None = None


class LimitArgs(Args):
    case_id: str
    as_of: str | None = None
    deadline: str | None = None


class SegmentArgs(Args):
    ad_id: str | None = None
    delivery_id: str | None = None
    case_id: str | None = None
    as_of: str | None = None


class InspectArgs(Args):
    ad_id: str
    question: str = Field(min_length=1, max_length=500)
    start_ms: int | None = Field(None, ge=0)
    end_ms: int | None = Field(None, ge=0)


class PlanArgs(Args):
    case_id: str
    budget_cents: int | None = Field(None, ge=0, le=100_000_000)
    as_of: str | None = None
    deadline: str | None = None
    secondary_limit_pct: float | None = Field(None, ge=0, le=100, allow_inf_nan=False)
    min_confirmed_outcomes: int | None = Field(None, ge=1, le=100_000)
    regions_only: list[str] | None = None
    exclude_ad_ids: list[str] | None = None


class CompareArgs(Args):
    turn_a: Literal["previous"] = "previous"
    turn_b: Literal["current"] = "current"


class Resolves(Args):
    case_id: str | None = None
    campaign_id: str | None = None
    region: str | None = None
    ad_ids: list[str] | None = None
    pool_across_cases: bool | None = None
    comparison_id: str | None = None
    scope: Literal["all_history_pooled"] | None = None  # a free choice: no record stands behind it
    deadline: str | None = None


class AskOptionArgs(Args):
    label: str = Field(min_length=1, max_length=160)
    resolves: Resolves = Resolves()


class AskArgs(Args):
    question: str = Field(min_length=1, max_length=300)
    options: list[AskOptionArgs] = Field(min_length=2, max_length=4)


def _ask(ctx: ToolContext, args) -> ToolResult:
    return ToolResult()  # the loop ends the turn with it


TOOLS: dict[str, Tool] = {tool.name: tool for tool in (
    Tool("resolve_entity", ResolveArgs, entities.resolve_entity, "Matched the name you used to the data"),
    Tool("get_campaign", CampaignArgs, entities.get_campaign, "Read the campaign brief"),
    Tool("list_ads", ListAdsArgs, inventory.list_ads, "Listed the ads"),
    Tool("list_placements", PlacementArgs, inventory.list_placements, "Listed the placements"),
    Tool("search_catalog", SearchArgs, search.search_catalog, "Searched campaigns, decisions and ads"),
    Tool("find_cases", FindCasesArgs, inventory.find_cases, "Looked for matching decision snapshots"),
    Tool("get_performance", PerformanceArgs, performance.get_performance, "Computed results from the delivery reports"),
    Tool("get_ab_tests", TestArgs, performance.get_ab_tests, "Read the A/B tests"),
    Tool("check_guardrail", GuardrailArgs, guardrails.check_guardrail, "Checked the guardrail limit"),
    Tool("get_limits", LimitArgs, guardrails.get_limits, "Read the spending limits"),
    Tool("get_video_segments", SegmentArgs, performance.get_video_segments, "Read the video playback segments"),
    Tool("inspect_creative", InspectArgs, creative.inspect_creative, "Looked at the creative"),
    Tool("plan_budget", PlanArgs, planning.plan_budget, "Ran the budget planner"),
    Tool("compare_turns", CompareArgs, planning.compare_turns, "Compared with the earlier plan"),
    Tool(ASK, AskArgs, _ask, "Asked you to choose"),
)}


@cache
def _schemas() -> str:
    return SCHEMA_FILE.read_text(encoding="utf-8")


def schemas() -> list:
    """The `tools` parameter of a chat call."""
    return json.loads(_schemas())


def _plain(args: dict) -> str:
    parts = [f"{name}: {', '.join(map(str, value)) if isinstance(value, list) else value}"
             for name, value in args.items() if value not in (None, "", [])]
    return "; ".join(parts)[:240]


def parse(name: str, arguments: dict) -> BaseModel:
    """The validated arguments of one call; ToolError says what is wrong."""
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError(f"there is no tool {name!r}")
    try:
        return tool.args.model_validate(arguments)
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in error.errors()[:4])
        raise ToolError(f"wrong arguments for {name}: {problems}") from None


def _spelled(ctx: ToolContext, args: BaseModel) -> BaseModel:
    """The call with its places and platform as the data writes them, so a spelling never reads as no results."""
    def known(typed: str) -> str:
        found = place_name(ctx.catalog, typed)
        if found is None:
            case = ctx.catalog.scenarios.get(getattr(args, "case_id", None) or "")
            there = places(case) if case else ctx.catalog.regions(getattr(args, "campaign_id", None) or None)
            raise ToolError(f"no place by that name is in the data; the places are {join(there or ctx.catalog.regions())}")
        return found

    update = {}
    if getattr(args, "region", None):
        update["region"] = known(args.region)
    if getattr(args, "regions_only", None):
        update["regions_only"] = [known(place) for place in args.regions_only]
    if getattr(args, "platform", None):
        names = sorted({s.platform for c in ctx.catalog.scenarios.values() for s in c.scopes if s.platform})
        found = next((name for name in names if name_key(name) == name_key(args.platform)), None)
        if found is None:
            raise ToolError(f"no platform by that name is in the data; the platforms are {join(names)}")
        update["platform"] = found
    return args.model_copy(update=update)


def run_tool(ctx: ToolContext, name: str, arguments: dict) -> tuple[ToolResult, ToolStep]:
    """Never raises for a bad call: the result says how to fix it. A refused key or an empty account does raise."""
    ctx.reads = {}
    started = time.monotonic()
    try:
        args = _spelled(ctx, parse(name, arguments))  # says which tool or argument is wrong
        result = TOOLS[name].run(ctx, args)
    except FatalLLMError:
        raise
    except (ToolError, ValueError) as error:
        result = ToolResult(error=str(error)[:400])
    except (KeyError, LookupError, TypeError, ArithmeticError) as error:  # a fault of ours, not of the question
        result = ToolResult(error=f"{name} could not read the data ({type(error).__name__}); try other arguments")
    failed = bool(result.error) and result.error != "ambiguous"
    step = ToolStep(
        name=name, purpose=TOOLS[name].purpose if name in TOOLS else name, args=_plain(arguments),
        rows_read={table: len(ids) for table, ids in sorted(ctx.reads.items())},
        duration_ms=int((time.monotonic() - started) * 1000), status="failed" if failed else "ran",
        detail="Several choices fit, so you were asked." if result.error == "ambiguous" else result.error[:200])
    return result, step
