"""resolve_entity and get_campaign: the names a user writes become IDs in the data."""
from __future__ import annotations

from difflib import SequenceMatcher

from ...data.store import id_number
from ...format import join, money
from .. import retrieval, verify
from ..types import ToolContext, ToolResult
from . import search
from .common import (ToolError, brand_of, cite, name_key, need_campaign, places, search_index, settle, short)

CLOSE, CONTAINED = 0.8, 0.85
KINDS = ("brand", "campaign", "region", "ad", "case", "platform")


def _score(said: str, name: str) -> float:
    if said == name:
        return 1.0
    if len(said) >= 4 and (said in name or (len(name) >= 4 and name in said)):
        return CONTAINED
    return SequenceMatcher(None, said, name).ratio()


def _names(ctx: ToolContext, kind: str, campaign_id: str | None):
    """(id, name to match, role, campaign_id) for one kind."""
    catalog = ctx.catalog
    scenarios = catalog.scenarios_of(campaign_id) if campaign_id else catalog.scenarios.values()
    if kind == "brand":
        for row in catalog.brands():
            yield row["brand"], row["brand"], "client", row["campaign_id"]
        clients = {row["brand"] for row in catalog.brands()}
        for brand, owner in dict.fromkeys((a.brand, a.campaign_id) for a in catalog.ads.values() if a.source != "campaign"):
            if brand not in clients and (campaign_id in (None, owner)):
                yield brand, brand, "peer", owner
    elif kind == "campaign":
        for row in catalog.brands():
            yield row["campaign_id"], row["campaign_id"], "client", row["campaign_id"]
            yield row["campaign_id"], row["title"], "client", row["campaign_id"]
    elif kind == "region":
        for name, owner in dict.fromkeys((p.region, s.campaign_id) for s in scenarios for p in s.scopes):
            yield name, name, "", campaign_id or owner
    elif kind == "platform":
        for name in dict.fromkeys(p.platform for s in scenarios for p in s.scopes if p.platform):
            yield name, name, "", campaign_id
    elif kind == "ad":
        for ad in catalog.ads.values():
            if campaign_id in (None, ad.campaign_id):
                yield ad.ad_id, ad.ad_id, "client" if ad.source == "campaign" else "peer", ad.campaign_id
    elif kind == "case":
        for s in scenarios:
            yield s.scenario_id, s.scenario_id, "", s.campaign_id


def _candidates(ctx: ToolContext, text: str, kind: str, campaign_id: str | None) -> list[dict]:
    said, found = name_key(text), {}
    for one in KINDS if kind == "any" else (kind,):
        scoped = None if one in ("brand", "campaign") else campaign_id
        for entity_id, name, role, owner in _names(ctx, one, scoped):
            if one in ("ad", "case"):  # IDs match exactly, or by their number after the same word
                score = 1.0 if said == name_key(name) else 0.0
            else:
                score = _score(said, name_key(name))
            key = (one, entity_id)
            if score >= CLOSE and score > found.get(key, {}).get("score", 0):
                found[key] = {"kind": one, "id": entity_id, "role": role, "campaign_id": owner,
                              "score": round(score, 2)}
    return sorted(found.values(), key=lambda c: (-c["score"], c["role"] == "peer", str(c["id"])))


def _existing(ctx: ToolContext, kind: str, campaign_id: str | None) -> str:
    if kind == "brand":
        return f"Client brands: {join(sorted(r['brand'] for r in ctx.catalog.brands()))}."
    names = dict.fromkeys(entity_id for entity_id, *_ in _names(ctx, kind, campaign_id))
    where = f" in the {brand_of(ctx, campaign_id)} campaign" if campaign_id else ""
    return f"{kind.capitalize()}s{where}: {join(list(names)[:20]) or 'none'}."


def resolve_entity(ctx: ToolContext, args) -> ToolResult:
    campaign_id = args.campaign_id or ctx.used.get("campaign_id") or ctx.state.campaign_id
    found = _candidates(ctx, args.text, args.kind, campaign_id)
    if not found and campaign_id:  # it may belong to another campaign; say where rather than "nowhere"
        elsewhere = _candidates(ctx, args.text, args.kind, None)
        if elsewhere and elsewhere[0]["score"] == 1.0 and args.kind in ("ad", "case", "brand", "campaign"):
            found = elsewhere
    near = ""
    if not campaign_id:  # across every client, a near spelling of a place is as likely to be another city
        near = next((str(c["id"]) for c in found if c["kind"] == "region" and c["score"] < 1.0), "")
        found = [c for c in found if c["kind"] != "region" or c["score"] == 1.0]
    if not found and args.kind == "ad" and not any(ch.isdigit() for ch in args.text):
        raise ToolError(f"{args.text!r} is a description, not an ad ID, and ads have no titles. Find the ad with "
                        "list_ads (its format and copy) or get_video_segments (what a video shows), for the decision "
                        "in the conversation state.")
    if not found:
        unplaced = _unplaced(ctx, args, campaign_id)
        if unplaced is not None:
            return unplaced
        kind = "name" if args.kind == "any" else args.kind
        ctx.note_understood(f'"{args.text}" is not a {kind} in this data')
        fact = ctx.ledger.add(f"{kind} named {args.text!r}", None, "text", status="unavailable",
                              display="not in the data")
        listed = _existing(ctx, "region" if args.kind == "any" else args.kind, campaign_id)
        # The note is what the writer may quote figures from, so it does not repeat the words the model sent.
        notes = [f"No {kind} by that name exists. {listed} If it was a nickname, short form, typo or translation of "
                 "one of these, call again with the full name. Otherwise do not substitute another."]
        if near:
            notes.append(f"The nearest spelling in the whole data is {near!r}, possibly another client's. Use it only "
                         "if the user's word is a typo of it.")
        if args.kind in ("ad", "any"):
            notes.append("Ads have no titles: an ad is found by its ID, its format or the decision it ran for. If the "
                         "words were a description, use list_ads or get_video_segments instead.")
        return ToolResult(facts=[fact], notes=notes, missing=True)
    exact = [c for c in found if c["score"] == 1.0]
    best = exact if exact else found
    result = ToolResult(rows=found[:6])
    if len({(c["kind"], c["id"]) for c in best}) > 1 and args.kind != "any":
        result.options = [{"label": str(c["id"]), "resolves": _resolves(c)} for c in best[:4]]
        result.notes.append("Several names are close. Ask which one with ask_user.")
        return result
    _take(ctx, best[0], result)
    return result


def _unplaced(ctx: ToolContext, args, campaign_id: str | None) -> ToolResult | None:
    """A name no lookup knows is searched for again, another way. None: two searches found nothing, so it may be
    called missing. Otherwise the closest entries, and nothing may be called missing."""
    methods: dict = {"name": []}
    if args.kind in ("ad", "case"):  # an ID is either on record or not
        record = ctx.store.lookup(args.text.strip())
        methods["record"] = [record] if record else []
        return None if verify.proven_absent(methods) else ToolResult(
            notes=[f"{args.text} is on record but not as an {args.kind} of this campaign."])
    if args.kind in ("region", "platform"):
        names = list(dict.fromkeys(str(entity_id) for entity_id, *_ in _names(ctx, args.kind, campaign_id)))
        index = retrieval.TextIndex({name: name for name in names})
        entries = [{"id": name, "about": name} for name in names]
    else:
        index, entries = search_index(ctx).campaigns, search.campaign_entries(ctx)
    scores = index.scores(args.text)
    methods["words"] = search.top(scores)
    if ctx.client_factory is not None:
        methods["meaning"] = search.meaning.match(ctx.client_factory, ctx.usage, kind=args.kind, wanted=args.text,
                                                  message=ctx.question, entries=entries)
    if verify.proven_absent(methods):
        return None
    close = methods.get("meaning") or methods["words"] or sorted(
        (e["id"] for e in entries), key=lambda i: -_score(name_key(args.text), name_key(
            ctx.catalog.brand_of(i) if i in scores and args.kind not in ("region", "platform") else i)))[:search.SHOWN]
    campaigns = args.kind not in ("region", "platform")
    rows = [{"id": i, "brand": brand_of(ctx, i)} if campaigns else {"id": i} for i in close]
    called = join([f"{r['brand']} ({r['id']})" if campaigns else r["id"] for r in rows]) or "none"
    ctx.note_understood(f'"{args.text}" is not a name in the data; closest: {called}')
    return ToolResult(rows=rows, candidates=[r["id"] for r in rows], notes=[
        f"Nothing is named that. Closest: {called}. If the user means one of these, use its ID and answer. If it is "
        "not clear, ask with ask_user. Do not write that it is not in the data."])


def _resolves(found: dict) -> dict:
    slot = {"ad": "ad_ids", "case": "case_id", "region": "region", "campaign": "campaign_id",
            "brand": "campaign_id"}.get(found["kind"], "region")
    return {slot: [found["id"]] if slot == "ad_ids" else found["campaign_id"] if found["kind"] == "brand"
            else found["id"]}


def _take(ctx: ToolContext, found: dict, result: ToolResult) -> None:
    """One clear match: remember it."""
    kind, entity_id, owner = found["kind"], found["id"], found["campaign_id"]
    if found["role"] == "peer" and kind == "brand":
        fact = ctx.ledger.add(f"{entity_id}", "competitor", "text", display=(
            f"a competitor (peer) brand in the {brand_of(ctx, owner)} campaign: reference only, never funded"))
        result.facts.append(fact)
        ctx.note_understood(f"{entity_id} is a competitor brand in {owner}")
        ctx.note_rule("Competitor ads are reference only and are never funded or counted as the client's.")
        return
    if kind in ("brand", "campaign"):
        settle(ctx, campaign_id=owner)
        ctx.note_understood(f"{brand_of(ctx, owner)} is the client of {owner}")
    elif kind == "region":
        settle(ctx, region=entity_id)
        ctx.note_understood(f"{entity_id} is a place in the data")
    elif kind == "ad":
        if found["role"] == "client":
            settle(ctx, campaign_id=owner)
        ctx.used["focus_ads"] = tuple(dict.fromkeys((*ctx.used.get("focus_ads", ()), entity_id)))
        ctx.note_understood(f"{entity_id} is a {found['role']} ad of {owner}")
    elif kind == "case":
        ctx.established_cases.add(entity_id)
        settle(ctx, campaign_id=owner, case_id=entity_id)
        ctx.note_understood(f"{entity_id} is a decision of {brand_of(ctx, owner)}")
    else:
        ctx.note_understood(f"{entity_id} is a platform in the data")


def brief_fields(ctx: ToolContext, campaign_id: str) -> dict:
    trace: list = []
    fields = retrieval.brief_of(ctx.store, campaign_id, trace)
    ctx.read(trace)
    fields["goal"] = short(fields["goal"], 300)
    return fields


def get_campaign(ctx: ToolContext, args) -> ToolResult:
    if not args.campaign_id:
        return _all_campaigns(ctx)
    campaign_id = need_campaign(ctx, args.campaign_id)
    fields, brand = brief_fields(ctx, campaign_id), brand_of(ctx, campaign_id)
    scenarios = ctx.catalog.scenarios_of(campaign_id)
    regions = sorted({p for s in scenarios for p in places(s)})
    add = ctx.ledger.add
    facts = [add(f"Total budget in the {brand} brief", retrieval.usd_cents(fields.get("Total budget")), "usd_cents",
                 sources=[campaign_id]),
             add(f"Testing allowance in the {brand} brief", retrieval.usd_cents(fields.get("Testing allowance")), "usd_cents",
                 sources=[campaign_id]),
             add(f"Decision snapshots of {brand}", len(scenarios), "count", sources=[campaign_id]),
             add(f"Places of the {brand} campaign", join(regions), sources=[campaign_id])]
    for label, name in (("Goal", "goal"), ("Primary metric", "Primary metric"),
                        ("Qualifying outcome", "Qualifying outcome")):
        if fields.get(name):
            facts.append(add(f"{label} ({brand})", short(fields[name], 300), sources=[campaign_id]))
    cite(ctx, [campaign_id])
    settle(ctx, campaign_id=campaign_id)
    ctx.note_understood(f"{brand} is the client of {campaign_id}")
    return ToolResult(facts=facts)


def _all_campaigns(ctx: ToolContext) -> ToolResult:
    rows = []
    for row in ctx.catalog.brands():
        budget = retrieval.usd_cents(brief_fields(ctx, row["campaign_id"]).get("Total budget"))
        rows.append({"campaign_id": row["campaign_id"], "client": row["brand"], "budget_cents": budget or 0})
    rows.sort(key=lambda r: (-r["budget_cents"], id_number(r["campaign_id"])))
    if not rows:
        raise ToolError("there are no campaigns in the data")
    facts = [ctx.ledger.add("Campaigns in the data", len(rows), "count")]
    for rank, row in enumerate(rows[:3], 1):
        place = {1: "Largest", 2: "Second largest", 3: "Third largest"}[rank]
        facts.append(ctx.ledger.add(
            f"{place} total budget: {row['client']} ({row['campaign_id']})", row["budget_cents"], "usd_cents",
            sources=[row["campaign_id"]], group="rank"))
        cite(ctx, [row["campaign_id"]])
    ctx.note_rule("Total budgets are read from the 30 campaign briefs.")
    shown = [{"campaign_id": r["campaign_id"], "client": r["client"], "total_budget": money(r["budget_cents"])}
             for r in rows]
    return ToolResult(facts=facts, rows=shown)
