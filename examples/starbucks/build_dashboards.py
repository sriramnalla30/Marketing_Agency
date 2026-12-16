"""Build the Starbucks learning dashboards from the project dataset.

Reads the challenge repo's dataset/ folder (read-only), keeps only what belongs to the Starbucks campaign
(campaign_03), and writes, next to this file:

    data/    one CSV per table, Starbucks rows only, plus the brief
    media/   the Starbucks videos and the one peer (Dunkin') picture
    assets/data.js   the same rows as one JavaScript object, so the pages open straight from disk

Run:  python build_dashboards.py            (any Python 3.9+, standard library only)
      python build_dashboards.py --repo PATH_TO/this-repo
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path

CAMPAIGN = "campaign_03"
HERE = Path(__file__).resolve().parent
DEFAULT_REPO = HERE.parents[1]

FAMILIES = {  # what the creative is, worked out from the media file (or its absence)
    "scheduled-pickup": "Pickup-time video",
    "payment-and-rewards": "Rewards video",
}


def connect(dataset: Path, name: str) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{(dataset / name).as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def rows(dataset: Path, db: str, sql: str, args=()) -> list[dict]:
    con = connect(dataset, db)
    try:
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def marks(values) -> str:
    return ",".join("?" * len(values))


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, records: list[dict], columns: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = columns or (list(records[0]) if records else [])
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def family_of(ad: dict) -> str:
    if ad["ad_source"] == "peer":
        return "Peer ad (Dunkin')"
    path = ad["media_path"] or ""
    for key, name in FAMILIES.items():
        if key in path:
            return name
    return "Text only" if not path else "Other video"


def number(value):
    if value in (None, ""):
        return None
    value = float(value)
    return int(value) if value.is_integer() else value


def build(repo: Path) -> dict:
    dataset = repo / "dataset"
    if not (dataset / "ads.sqlite").exists():
        sys.exit(f"No dataset found at {dataset}")

    # -- campaign brief ------------------------------------------------------------------------------------
    brief_path = next(p for p in (dataset / "campaign_briefs").glob("*.md") if CAMPAIGN in p.read_text(encoding="utf-8"))
    brief = brief_path.read_text(encoding="utf-8")

    # -- ads -----------------------------------------------------------------------------------------------
    ads = rows(dataset, "ads.sqlite", "select * from ads where campaign_id=? order by length(ad_id), ad_id", (CAMPAIGN,))
    for ad in ads:
        ad["family"] = family_of(ad)
        ad["media_file"] = Path(ad["media_path"]).name if ad["media_path"] else ""
    ad_ids = [a["ad_id"] for a in ads]
    own_ads = [a["ad_id"] for a in ads if a["ad_source"] == "campaign"]
    peer_ads = [a["ad_id"] for a in ads if a["ad_source"] == "peer"]

    # -- requests (the questions) ----------------------------------------------------------------------------
    requests = []
    for name, split in (("sample_marketing_requests.csv", "sample"), ("marketing_requests.csv", "scored")):
        for r in read_csv(dataset / name):
            if r["campaign_id"] == CAMPAIGN:
                requests.append({**r, "split": split})
    requests.sort(key=lambda r: int(r["case_id"].split("_")[1]))
    case_ids = [r["case_id"] for r in requests]

    # -- placements (scopes) ---------------------------------------------------------------------------------
    scopes = rows(dataset, "case_scopes.sqlite", f"select * from case_scopes where case_id in ({marks(case_ids)})", case_ids)
    scope_ids = [s["scope_id"] for s in scopes]
    scope_by_id = {s["scope_id"]: s for s in scopes}

    # -- delivery records: the campaign's own placements, plus the peer ad's -----------------------------------
    deliveries = rows(dataset, "delivery_report.sqlite",
                      f"select * from delivery_report where scope_id in ({marks(scope_ids)}) order by delivery_date, delivery_id", scope_ids)
    peer_deliveries = rows(dataset, "delivery_report.sqlite",
                           f"select * from delivery_report where ad_id in ({marks(peer_ads)}) order by delivery_date", peer_ads)
    known = {d["delivery_id"] for d in deliveries}
    peer_deliveries = [d for d in peer_deliveries if d["delivery_id"] not in known]
    for d in peer_deliveries:
        d["peer"] = 1
    for d in deliveries:
        d["peer"] = 0
    all_deliveries = deliveries + peer_deliveries
    extra_scopes = [s for s in rows(dataset, "case_scopes.sqlite",
                                    f"select * from case_scopes where scope_id in ({marks([d['scope_id'] for d in peer_deliveries])})",
                                    [d["scope_id"] for d in peer_deliveries]) if s["scope_id"] not in scope_by_id]
    for s in extra_scopes:
        scope_by_id[s["scope_id"]] = s
    delivery_ids = [d["delivery_id"] for d in all_deliveries]
    assert {d["ad_id"] for d in deliveries} <= set(own_ads), "a Starbucks placement ran an ad outside the campaign"

    # -- results ---------------------------------------------------------------------------------------------
    outcomes = rows(dataset, "outcome_reports.sqlite",
                    f"select * from outcome_reports where delivery_id in ({marks(delivery_ids)}) order by delivery_id, event, reported_on, report_id", delivery_ids)
    uninstalls = rows(dataset, "secondary_reports.sqlite",
                      f"select * from secondary_reports where delivery_id in ({marks(delivery_ids)}) order by delivery_id, reported_on", delivery_ids)
    segments = rows(dataset, "video_segment_metrics.sqlite",
                    f"select * from video_segment_metrics where delivery_id in ({marks(delivery_ids)}) order by delivery_id, segment_start_ms", delivery_ids)
    limits = rows(dataset, "ad_limits.sqlite",
                  f"select * from ad_limits where scope_id in ({marks(scope_ids)}) order by scope_id, reported_on", scope_ids)
    for lim in limits:
        lim["case_id"] = scope_by_id[lim["scope_id"]]["case_id"]

    # -- A/B comparisons: every arm of every comparison that touches a Starbucks delivery ---------------------
    ab_all = rows(dataset, "ab_tests.sqlite", "select * from ab_tests order by comparison_id, arm_id, delivery_id")
    touched = {r["comparison_id"] for r in ab_all if r["delivery_id"] in known}
    ab_tests = [r for r in ab_all if r["comparison_id"] in touched]
    missing = {r["delivery_id"] for r in ab_tests} - set(delivery_ids)
    assert not missing, f"comparison arms outside the Starbucks records: {sorted(missing)}"

    # -- join the latest result onto each delivery record ----------------------------------------------------
    latest: dict[tuple, dict] = {}
    first: dict[tuple, dict] = {}
    for r in outcomes:
        key = (r["delivery_id"], r["event"])
        first.setdefault(key, r)
        latest[key] = r
    unin = {}
    for r in uninstalls:
        unin[r["delivery_id"]] = r
    family = {a["ad_id"]: a["family"] for a in ads}
    seen: set = set()
    joined = []
    for d in all_deliveries:
        s = scope_by_id[d["scope_id"]]
        inst = latest.get((d["delivery_id"], "attributed_new_install"))
        order = latest.get((d["delivery_id"], "first_fulfilled_attributed_app_order"))
        order0 = first.get((d["delivery_id"], "first_fulfilled_attributed_app_order"))
        un = unin.get(d["delivery_id"])
        rec = {
            "delivery_id": d["delivery_id"], "case_id": s["case_id"] if not d["peer"] else "", "scope_id": d["scope_id"],
            "peer": d["peer"], "ad_id": d["ad_id"], "family": family[d["ad_id"]], "country": s["country"], "region": s["region"],
            "platform": s["platform"], "audience": s["audience"], "eligible": s["eligible"] if not d["peer"] else "",
            "delivery_date": d["delivery_date"], "impressions": d["impressions"], "clicks": d["clicks"],
            "interactions": d["interactions"], "video_starts": d["video_starts"], "spend_usd": d["spend_usd"],
            "installs": inst["count"] if inst else None, "first_orders": order["count"] if order else None,
            "first_orders_first_report": order0["count"] if order0 else None,
            "result_reported_on": order["reported_on"] if order else None,
            "revised": int(bool(order0 and order and order0["report_id"] != order["report_id"])),
            "uninstalled": un["numerator"] if un else None, "uninstall_base": un["denominator"] if un else None,
        }
        key = (rec["ad_id"], rec["region"], rec["platform"], rec["audience"], rec["eligible"], rec["delivery_date"],
               rec["impressions"], rec["clicks"], rec["spend_usd"], rec["installs"], rec["first_orders"])
        rec["unique"] = int(key not in seen)
        seen.add(key)
        rec["cost_per_first_order"] = round(rec["spend_usd"] / rec["first_orders"], 2) if rec["first_orders"] else None
        rec["uninstall_rate_pct"] = round(100 * rec["uninstalled"] / rec["uninstall_base"], 1) if rec["uninstall_base"] else None
        joined.append(rec)

    # -- what the agent answered (scored cases) and the sample answers ---------------------------------
    def answers(path: Path, label: str) -> list[dict]:
        out = []
        if not path.exists():
            return out
        for r in read_csv(path):
            if r["case_id"] in case_ids and (r.get("allocations_json") or r.get("rationale")):
                out.append({"case_id": r["case_id"], "source": label,
                            "allocations": json.loads(r["allocations_json"] or "[]"),
                            "unallocated_budget_usd": number(r["unallocated_budget_usd"]),
                            "rationale": r["rationale"]})
        return out

    agent_answers = answers(repo / "output.csv", "Our agent (output.csv)")
    sample_answers = answers(dataset / "sample_output.csv", "Sample answer")

    # -- the single place the page reads from --------------------------------------------------------------------
    brief_title = re.search(r"^#\s*(.+)$", brief, re.M).group(1).strip()
    return {
        "campaign_id": CAMPAIGN, "brief_title": brief_title, "brief": brief, "ads": ads, "requests": requests,
        "scopes": scopes, "deliveries": joined, "outcomes": outcomes, "uninstalls": uninstalls, "segments": segments,
        "limits": limits, "ab_tests": ab_tests, "agent_answers": agent_answers, "sample_answers": sample_answers,
        "files": {"dataset": str(dataset), "media": [a["media_path"] for a in ads if a["media_path"]]},
    }


def check(data: dict) -> None:
    """Numbers I told the user earlier; if the dataset or this script drifts, fail loudly."""
    own = [a for a in data["ads"] if a["ad_source"] == "campaign"]
    assert len(own) == 8, len(own)
    assert len(data["requests"]) == 19
    assert len(data["scopes"]) == 40
    assert len([d for d in data["deliveries"] if not d["peer"]]) == 77
    peer = {d["delivery_id"] for d in data["deliveries"] if d["peer"]}
    assert sum(1 for o in data["outcomes"] if o["delivery_id"] not in peer) == 164
    assert sum(1 for u in data["uninstalls"] if u["delivery_id"] not in peer) == 80
    assert sum(1 for s in data["segments"] if s["delivery_id"] not in peer) == 64
    assert len(data["limits"]) == 47
    ad12 = [d for d in data["deliveries"] if d["ad_id"] == "ad_12"]
    assert len(ad12) == 28 and round(sum(d["spend_usd"] for d in ad12), 2) == 15320.6


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, default=DEFAULT_REPO, help="the repository folder")
    args = parser.parse_args()
    repo = args.repo.resolve()
    data = build(repo)

    out = HERE / "data"
    out.mkdir(exist_ok=True)
    (out / "campaign_brief.md").write_text(data["brief"], encoding="utf-8", newline="\n")
    write_csv(out / "ads.csv", data["ads"], ["ad_id", "campaign_id", "ad_source", "brand", "family", "cta", "ad_copy", "media_path"])
    write_csv(out / "requests.csv", data["requests"])
    write_csv(out / "placements.csv", data["scopes"])
    write_csv(out / "delivery_records.csv", data["deliveries"])
    write_csv(out / "outcome_reports.csv", data["outcomes"])
    write_csv(out / "uninstall_reports.csv", data["uninstalls"])
    write_csv(out / "video_segments.csv", data["segments"])
    write_csv(out / "ab_tests.csv", data["ab_tests"])
    write_csv(out / "booking_limits.csv", data["limits"])
    flat = [{"case_id": a["case_id"], "source": a["source"], "allocations": json.dumps(a["allocations"]),
             "unallocated_budget_usd": a["unallocated_budget_usd"], "rationale": a["rationale"]}
            for a in data["agent_answers"] + data["sample_answers"]]
    write_csv(out / "answers.csv", flat, ["case_id", "source", "allocations", "unallocated_budget_usd", "rationale"])

    media_out = HERE / "media"
    media_out.mkdir(exist_ok=True)
    for ad in data["ads"]:
        if ad["media_path"]:
            source = repo / "dataset" / ad["media_path"]
            shutil.copyfile(source, media_out / source.name)

    (HERE / "assets").mkdir(exist_ok=True)
    payload = json.dumps({k: v for k, v in data.items() if k != "files"}, ensure_ascii=True, separators=(",", ":"))
    (HERE / "assets" / "data.js").write_text(f"window.SBUX={payload};\n", encoding="utf-8", newline="\n")
    check(data)
    unique = sum(d["unique"] for d in data["deliveries"] if not d["peer"])
    print(f"Starbucks ({CAMPAIGN}): {len(data['ads'])} ads, {len(data['requests'])} requests, {len(data['scopes'])} placements, "
          f"{len([d for d in data['deliveries'] if not d['peer']])} delivery records ({unique} unique), "
          f"{len(data['outcomes'])} result reports, {len(data['uninstalls'])} uninstall reports, {len(data['segments'])} video rows, "
          f"{len(data['ab_tests'])} test rows, {len(data['limits'])} booking limits, {len(data['agent_answers'])} agent answers.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
