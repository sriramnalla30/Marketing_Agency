"""inspect_creative: what an ad's image or video shows. It describes; it never states a result."""
from __future__ import annotations

from ...creative.media import tools_missing
from ...llm.client import FatalLLMError, LLMError
from ...llm.env import ConfigError
from .. import prompting
from ..types import ToolContext, ToolResult
from .common import ToolError, cite, need_ad, settle, short


def inspect_creative(ctx: ToolContext, args) -> ToolResult:
    ad = need_ad(ctx, args.ad_id)
    record = ctx.store.ad(args.ad_id)
    cite(ctx, [args.ad_id])
    ctx.read([{"returned_ids": [args.ad_id]}])
    settle(ctx, focus_ads=(args.ad_id,))
    text = ctx.ledger.add(f"Copy of {args.ad_id}", short(ad.ad_copy, 300), sources=[args.ad_id], group="copy")
    if not record["media_paths"]:
        return ToolResult(facts=[text], notes=[f"{args.ad_id} is a text ad: there is no image or video to look at."])
    if ctx.client_factory is None or ctx.media is None or tools_missing():
        raise ToolError("pictures and video cannot be looked at here; answer from the copy and the numbers")
    windows = None
    if args.start_ms is not None and args.end_ms is not None and args.end_ms > args.start_ms:
        windows = [(args.start_ms, args.end_ms)]
    shots = ctx.media.shots(record["media_paths"], windows)
    if not shots:
        raise ToolError(f"the media of {args.ad_id} could not be read")
    system, version = prompting.load("inspect")
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": f"Question: {args.question}\nFrames: {', '.join(n for n, _ in shots)}"}]
    try:
        client = ctx.client_factory()
        reply = client.chat_json("inspect_creative", messages, usage=ctx.usage, model=client.settings.model_vision,
                                 prompt_version=version, images=[data for _, data in shots], max_tokens=800)
    except FatalLLMError:
        raise
    except (LLMError, ConfigError):
        raise ToolError("the model did not answer about the picture; do not describe it") from None
    facts = [text]
    for label, key in (("What the frames show", "shows"), ("Text visible in the frames", "visible_text")):
        said = reply.get(key)
        if said:
            facts.append(ctx.ledger.add(f"{label} of {args.ad_id}", short(str(said), 500), sources=[args.ad_id],
                                        group="seen"))
    ctx.note_rule("Creative descriptions come from the model looking at frames; they predict nothing about results.")
    return ToolResult(facts=facts)
