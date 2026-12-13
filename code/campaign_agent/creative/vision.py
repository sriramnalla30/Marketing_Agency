"""What the ads show: booking conditions checked against the served creative, and plain descriptions."""
from __future__ import annotations

import json

from .. import prompts
from ..llm.client import FatalLLMError, LLMError
from ..planning.constrain import conditions_for

DESCRIBE_LIMIT = 4
CHECK_IMAGES = 10  # a condition is judged on every image of the ad
WRONG_SHAPE = "the reply listed its requirements in the wrong shape"


def _ask(client, purpose: str, prompt_name: str, payload: dict, shots: list, usage: list) -> dict:
    prompt, version = prompts.load(prompt_name)
    messages = [{"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}]
    return client.chat_json(purpose, messages, usage=usage, model=client.settings.model_vision, prompt_version=version,
                            images=[data for _, data in shots] or None, max_tokens=600)


def _verdict(reply: dict) -> tuple[bool | None, str]:
    """(met, what was seen). Code combines the requirements: one that fails fails the condition, and all of them
    have to pass. The model's own summary counts only when it listed none."""
    listed = reply.get("requirements")
    if listed is None or listed == []:
        met = reply.get("meets")
        return met if isinstance(met, bool) else None, str(reply.get("evidence") or "")
    parts = [p for p in listed if isinstance(p, dict)] if isinstance(listed, list) else []
    if not isinstance(listed, list) or len(parts) != len(listed):  # an entry that cannot be read never passes
        return False if any(p.get("met") is False for p in parts) else None, WRONG_SHAPE
    answers = [p.get("met") for p in parts]
    met = False if False in answers else True if all(a is True for a in answers) else None
    deciding = [p for p in parts if p.get("met") is not True] or parts
    return met, " ".join(f"{p.get('need')}: {str(p.get('seen')).rstrip('. ')}." for p in deciding)


def _windows(dossier: dict, ad_id: str, scope_id: str | None = None) -> list:
    """The stretches of video this ad actually played."""
    deliveries = [*dossier["deliveries"], *dossier["referenced"]["deliveries"], *dossier["peer"]["deliveries"]]
    return sorted({(row["segment_start_ms"], row["segment_end_ms"]) for d in deliveries
                   if d["ad_id"] == ad_id and scope_id in (None, d["scope_id"]) for row in d["video_segments"]})


def _ads(dossier: dict) -> dict:
    return {a["ad_id"]: a for a in [*dossier["peer"]["ads"], *dossier["referenced"]["ads"], *dossier["ads"]]}


def check_conditions(dossier: dict, pairs, terms, library, client, *, usage: list) -> tuple[dict, list]:
    """({(ad_id, scope_id): True | False | None}, one record per check). Unknown keeps the pair withheld."""
    notes = {g["current"]["limit_id"]: g["current"]["reason"] for g in dossier["ad_limits"]}
    ads, conditions, records = _ads(dossier), {}, []
    for ad_id, scope_id in pairs:
        rules = conditions_for(terms, ad_id, scope_id)
        if not rules or ad_id not in ads:
            continue
        ad = ads[ad_id]
        condition = " ".join(dict.fromkeys(notes.get(t.source_id) or t.text or t.quote for t in rules))
        keep = next((t.fields["keep_top_pct"] for t in rules if t.fields.get("keep_top_pct")), None)
        missed: list = []
        shots = library.shots(ad["media_paths"], _windows(dossier, ad_id, scope_id), keep, max_images=CHECK_IMAGES,
                              every_window=True, missed=missed) if library else []
        record = {"ad_id": ad_id, "scope_id": scope_id, "condition": condition, "frames": [s[0] for s in shots],
                  "missed": missed, "meets": None, "evidence": "", "shows": ""}
        if ad["media_paths"] and not library:
            record["evidence"] = "no media library was given, so nothing was looked at"
        elif ad["media_paths"] and not shots:
            record["evidence"] = "the media file could not be read"
        else:
            payload = {"condition": condition, "copy": ad["ad_copy"], "cta": ad["cta"], "media": ad["media_type"],
                       "frames": record["frames"]}
            if ad["media_type"] == "image":
                payload["image_count"] = len(ad["media_paths"])
            if keep:
                payload["render"] = f"top {keep:g}% of the image"
            try:
                reply = _ask(client, "media_check", "media_check", payload, shots, usage)
            except FatalLLMError:
                raise
            except LLMError as error:
                record["evidence"] = f"the check failed: {error}"
            else:
                record["meets"], record["evidence"] = _verdict(reply)
                record["shows"] = str(reply.get("shows") or "")
                if record["meets"] is True and missed:
                    record["meets"] = None
                    record["evidence"] = f"part of the media was not seen: {'; '.join(missed)}"
        conditions[(ad_id, scope_id)] = record["meets"]
        records.append(record)
    return conditions, records


def describe_media(dossier: dict, ad_ids, library, client, *, usage: list) -> tuple[list, list]:
    """(descriptions for the planner, warnings). One call per distinct file set, a few at most."""
    ads, seen, described, warnings = _ads(dossier), {}, [], []
    for ad_id in ad_ids:
        ad = ads.get(ad_id)
        if not ad or not ad["media_paths"] or not library:
            continue
        windows = _windows(dossier, ad_id)
        key = (tuple(ad["media_paths"]), tuple(windows))
        if key in seen:
            described[seen[key]]["ad_ids"].append(ad_id)
            continue
        if len(seen) >= DESCRIBE_LIMIT:
            break
        missed: list = []
        shots = library.shots(ad["media_paths"], windows, missed=missed)
        if not shots:
            warnings.append(f"media of {ad_id} could not be read: {'; '.join(missed)}")
            continue
        if missed:
            warnings.append(f"media of {ad_id} was only partly read: {'; '.join(missed)}")
        payload = {"media": ad["media_type"], "frames": [s[0] for s in shots]}
        try:
            reply = _ask(client, "media_describe", "media_describe", payload, shots, usage)
        except FatalLLMError:
            raise
        except LLMError as error:
            warnings.append(f"describing the media of {ad_id} failed: {error}")
            continue
        said = {k: reply[k] for k in ("shows", "visible_text", "frames") if reply.get(k)}
        if not said:
            warnings.append(f"the description of the media of {ad_id} was empty")
            continue
        seen[key] = len(described)
        described.append({"ad_ids": [ad_id], "brand": ad["brand"], "ad_source": ad["ad_source"], **said})
    return described, warnings
