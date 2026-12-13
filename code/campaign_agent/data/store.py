"""The one gateway to the dataset. Every time-aware method takes `as_of` and returns only what was
visible then. The store returns records and flags; it makes no decisions."""
from __future__ import annotations

import csv
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

TABLES = (
    "case_scopes", "delivery_report", "outcome_reports", "secondary_reports",
    "ad_limits", "ads", "ab_tests", "video_segment_metrics",
)
# table -> the column that holds its source_id
ID_COLUMNS = {
    "case_scopes": "scope_id",
    "delivery_report": "delivery_id",
    "outcome_reports": "report_id",
    "secondary_reports": "report_id",
    "ad_limits": "limit_id",
    "ads": "ad_id",
    "video_segment_metrics": "segment_report_id",
}
# source_id prefix -> column that dates the record. Prefixes not listed are never time-limited.
DATE_COLUMNS = {
    "delivery": "delivery_date",
    "outcome-report": "reported_on",
    "secondary-report": "reported_on",
    "ad-limit": "reported_on",
    "ab-test": "reported_on",
    "video-segment": "reported_on",
}
REQUEST_FILES = (("scored", "marketing_requests.csv"), ("sample", "sample_marketing_requests.csv"))
NUMERIC_REQUEST_FIELDS = ("budget_usd", "outcome_value_usd", "incentive_cost_usd", "secondary_limit_pct")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
CAMPAIGN_ID_LINE = re.compile(r"\*\*Campaign ID\*\*\W*?`(campaign_\d+)`")

csv.field_size_limit(10_000_000)


def id_number(source_id: str) -> int:
    match = re.search(r"(\d+)$", source_id)
    return int(match.group(1)) if match else 0


def read_csv(path: Path) -> tuple[list[str], list[dict]]:
    """Header and rows of a CRLF or LF file; line breaks inside a field are always LF."""
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = [
            {key: value.replace("\r\n", "\n") if isinstance(value, str) else value for key, value in row.items()}
            for row in reader
        ]
        return list(reader.fieldnames or []), rows


def _trace(trace: list | None, tool: str, args: dict, returned_ids) -> None:
    if trace is not None:
        trace.append({"tool": tool, "args": args, "returned_ids": list(returned_ids)})


def _parse_request(row: dict, split: str) -> dict:
    request = {key: value if value != "" else None for key, value in row.items()}
    for field in NUMERIC_REQUEST_FIELDS:
        if request.get(field) is not None:
            request[field] = float(request[field])
    request["split"] = split
    return request


def _id_list(ids) -> list[str]:
    """A list of the IDs given. A bare string would be read letter by letter and match nothing."""
    if isinstance(ids, str):
        raise TypeError(f"expected a collection of IDs, got the single string {ids!r}")
    return list(ids)


def _group_by(rows: list[dict], column: str) -> dict:
    grouped = defaultdict(list)
    for row in rows:
        grouped[row[column]].append(row)
    return dict(grouped)


class EvidenceStore:
    def __init__(self, dataset_dir: Path | str, requests_file: Path | str | None = None):
        """`requests_file` rows replace the request with the same case_id and add new ones."""
        self.dataset_dir = Path(dataset_dir).resolve()
        self._tables = {name: self._read_table(name) for name in TABLES}

        self._requests = {}
        for split, filename in REQUEST_FILES:
            for row in read_csv(self.dataset_dir / filename)[1]:
                self._requests[row["case_id"]] = _parse_request(row, split)
        if requests_file is not None:
            for row in read_csv(Path(requests_file))[1]:
                split = self._requests.get(row["case_id"], {}).get("split", "custom")
                self._requests[row["case_id"]] = _parse_request(row, split)

        self._briefs = {}
        for path in sorted((self.dataset_dir / "campaign_briefs").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            campaign_id = CAMPAIGN_ID_LINE.search(text).group(1)
            title = next((line.lstrip("# ").strip() for line in text.splitlines() if line.startswith("#")), "")
            self._briefs[campaign_id] = {"campaign_id": campaign_id, "file": path.name, "title": title, "text": text}

        self._records = {
            row[column]: row for table, column in ID_COLUMNS.items() for row in self._tables[table]
        }
        self._scopes_by_case = _group_by(self._tables["case_scopes"], "case_id")
        self._deliveries_by_scope = _group_by(self._tables["delivery_report"], "scope_id")
        self._deliveries_by_id = {r["delivery_id"]: r for r in self._tables["delivery_report"]}
        self._ads_by_id = {r["ad_id"]: r for r in self._tables["ads"]}
        self._outcomes = _group_by(self._tables["outcome_reports"], "delivery_id")
        self._secondaries = _group_by(self._tables["secondary_reports"], "delivery_id")
        self._limits = _group_by(self._tables["ad_limits"], "scope_id")
        self._segments = _group_by(self._tables["video_segment_metrics"], "delivery_id")
        self._comparisons = _group_by(self._tables["ab_tests"], "comparison_id")
        self._comparisons_by_delivery = defaultdict(set)
        for row in self._tables["ab_tests"]:
            self._comparisons_by_delivery[row["delivery_id"]].add(row["comparison_id"])

    def _read_table(self, name: str) -> list[dict]:
        uri = (self.dataset_dir / f"{name}.sqlite").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            return [dict(row) for row in connection.execute(f"SELECT * FROM {name}")]

    def row_counts(self, trace: list | None = None) -> dict:
        _trace(trace, "row_counts", {}, [])
        return {name: len(rows) for name, rows in self._tables.items()}

    # ---- requests and briefs -------------------------------------------------

    def request(self, case_id: str, trace: list | None = None) -> dict:
        request = dict(self._requests[case_id])
        _trace(trace, "request", {"case_id": case_id}, [case_id])
        return request

    def case_ids(self, split: str = "scored", trace: list | None = None) -> list[str]:
        ids = sorted((c for c, r in self._requests.items() if split in ("all", r["split"])), key=id_number)
        _trace(trace, "case_ids", {"split": split}, ids)
        return ids

    def brief(self, campaign_id: str, trace: list | None = None) -> dict:
        brief = dict(self._briefs[campaign_id])
        _trace(trace, "brief", {"campaign_id": campaign_id}, [campaign_id])
        return brief

    # ---- static records ------------------------------------------------------

    def scopes_for_case(self, case_id: str, trace: list | None = None) -> list[dict]:
        rows = sorted(self._scopes_by_case.get(case_id, []), key=lambda r: id_number(r["scope_id"]))
        _trace(trace, "scopes_for_case", {"case_id": case_id}, [r["scope_id"] for r in rows])
        return [dict(r) for r in rows]

    def ad(self, ad_id: str, trace: list | None = None) -> dict | None:
        row = self._ads_by_id.get(ad_id)
        _trace(trace, "ad", {"ad_id": ad_id}, [ad_id] if row else [])
        return self._with_media(row) if row else None

    def ads_for_campaign(self, campaign_id: str, source: str | None = None, trace: list | None = None) -> list[dict]:
        rows = sorted(
            (r for r in self._tables["ads"]
             if r["campaign_id"] == campaign_id and source in (None, r["ad_source"])),
            key=lambda r: id_number(r["ad_id"]),
        )
        _trace(trace, "ads_for_campaign", {"campaign_id": campaign_id, "source": source}, [r["ad_id"] for r in rows])
        return [self._with_media(r) for r in rows]

    def missing_media(self, trace: list | None = None) -> list[str]:
        """Media files the ads name that are not there."""
        absent = sorted({path for row in self._tables["ads"] for path in self._with_media(row)["media_paths"]
                         if not (self.dataset_dir / path).is_file()})
        _trace(trace, "missing_media", {}, absent)
        return absent

    def _with_media(self, row: dict) -> dict:
        paths = [p.strip() for p in (row["media_path"] or "").split("\n") if p.strip()]
        for path in paths:  # these files are later uploaded to a model
            if not (self.dataset_dir / path).resolve().is_relative_to(self.dataset_dir):
                raise ValueError(f"{row['ad_id']}: media path {path!r} is outside the dataset")
        absolute = [str(self.dataset_dir / p) for p in paths]
        media_type = None
        if paths:
            media_type = "image" if Path(paths[0]).suffix.lower() in IMAGE_SUFFIXES else "video"
        return {**row, "media_paths": paths, "media_abs_paths": absolute,
                "media_abs_path": absolute[0] if absolute else None, "media_type": media_type}

    # ---- time-aware records --------------------------------------------------

    def deliveries_for_scopes(self, scope_ids, as_of: str, trace: list | None = None) -> list[dict]:
        scope_ids = _id_list(scope_ids)
        rows = sorted(
            (r for s in set(scope_ids) for r in self._deliveries_by_scope.get(s, []) if r["delivery_date"] <= as_of),
            key=lambda r: id_number(r["delivery_id"]),
        )
        _trace(trace, "deliveries_for_scopes", {"scope_ids": list(scope_ids), "as_of": as_of},
               [r["delivery_id"] for r in rows])
        return [dict(r) for r in rows]

    def delivery(self, delivery_id: str, as_of: str, trace: list | None = None) -> dict | None:
        row = self._deliveries_by_id.get(delivery_id)
        visible = row is not None and row["delivery_date"] <= as_of
        _trace(trace, "delivery", {"delivery_id": delivery_id, "as_of": as_of}, [delivery_id] if visible else [])
        return dict(row) if visible else None

    def outcomes(self, delivery_ids, as_of: str, trace: list | None = None) -> dict:
        delivery_ids = _id_list(delivery_ids)
        result = self._snapshots(self._outcomes, delivery_ids, as_of, "event", "count")
        self._trace_groups(trace, "outcomes", delivery_ids, as_of, result)
        return result

    def secondaries(self, delivery_ids, as_of: str, trace: list | None = None) -> dict:
        delivery_ids = _id_list(delivery_ids)
        result = self._snapshots(self._secondaries, delivery_ids, as_of, "metric", "numerator")
        self._trace_groups(trace, "secondaries", delivery_ids, as_of, result)
        return result

    @staticmethod
    def _snapshots(index: dict, delivery_ids, as_of: str, key_column: str, value_column: str) -> dict:
        groups = defaultdict(list)
        for delivery_id in set(delivery_ids):
            for row in index.get(delivery_id, []):
                if row["reported_on"] <= as_of:
                    status = "pending" if row[value_column] is None else "reported"
                    groups[(delivery_id, row[key_column])].append({**row, "value_status": status})
        result = {}
        for key in sorted(groups, key=lambda k: (id_number(k[0]), k[1])):
            history = sorted(groups[key], key=lambda r: (r["reported_on"], id_number(r["report_id"])))
            result[key] = {"latest": history[-1], "history": history}
        return result

    @staticmethod
    def _trace_groups(trace, tool: str, delivery_ids, as_of: str, result: dict) -> None:
        _trace(trace, tool, {"delivery_ids": list(delivery_ids), "as_of": as_of},
               [r["report_id"] for group in result.values() for r in group["history"]])

    def _limit_rows(self, scope_ids) -> list[dict]:
        return [r for s in set(scope_ids) for r in self._limits.get(s, [])]

    @staticmethod
    def _limit_order(row: dict) -> tuple:
        return (row["effective_on"], row["reported_on"], id_number(row["limit_id"]))

    def ad_limits(self, scope_ids, as_of: str, trace: list | None = None) -> dict:
        """Limits in force at as_of, grouped by (scope_id, ad_id)."""
        scope_ids = _id_list(scope_ids)
        groups = defaultdict(list)
        for row in self._limit_rows(scope_ids):
            if row["reported_on"] <= as_of and row["effective_on"] <= as_of:
                groups[(row["scope_id"], row["ad_id"])].append(dict(row))
        result = {}
        for key in sorted(groups, key=lambda k: (id_number(k[0]), id_number(k[1]))):
            history = sorted(groups[key], key=self._limit_order)
            result[key] = {"current": history[-1], "history": history}
        _trace(trace, "ad_limits", {"scope_ids": list(scope_ids), "as_of": as_of},
               [r["limit_id"] for group in result.values() for r in group["history"]])
        return result

    def upcoming_limits(self, scope_ids, as_of: str, trace: list | None = None) -> list[dict]:
        """Limits already reported at as_of that take effect later. Citable, not enforced."""
        scope_ids = _id_list(scope_ids)
        rows = sorted(
            (dict(r) for r in self._limit_rows(scope_ids) if r["reported_on"] <= as_of < r["effective_on"]),
            key=lambda r: (id_number(r["scope_id"]), id_number(r["ad_id"]), *self._limit_order(r)),
        )
        _trace(trace, "upcoming_limits", {"scope_ids": list(scope_ids), "as_of": as_of}, [r["limit_id"] for r in rows])
        return rows

    def ab_tests(self, delivery_ids, as_of: str, trace: list | None = None) -> list[dict]:
        delivery_ids = _id_list(delivery_ids)
        ids = {c for d in set(delivery_ids) for c in self._comparisons_by_delivery.get(d, ())}
        tests = [self._comparison(c) for c in sorted(ids, key=id_number)]
        tests = [t for t in tests if t["reported_on"] <= as_of]
        _trace(trace, "ab_tests", {"delivery_ids": list(delivery_ids), "as_of": as_of},
               [t["comparison_id"] for t in tests])
        return tests

    def _comparison(self, comparison_id: str) -> dict:
        rows = sorted(self._comparisons[comparison_id],
                      key=lambda r: (id_number(r["arm_id"]), id_number(r["delivery_id"])))
        arms = [{k: v for k, v in r.items() if k not in ("comparison_id", "reported_on")} for r in rows]
        # The comparison is visible only once every arm is.
        return {"comparison_id": comparison_id, "reported_on": max(r["reported_on"] for r in rows), "arms": arms}

    def video_segments(self, delivery_ids, as_of: str, trace: list | None = None) -> list[dict]:
        delivery_ids = _id_list(delivery_ids)
        rows = sorted(
            (dict(r) for d in set(delivery_ids) for r in self._segments.get(d, []) if r["reported_on"] <= as_of),
            key=lambda r: (id_number(r["delivery_id"]), id_number(r["segment_report_id"])),
        )
        _trace(trace, "video_segments", {"delivery_ids": list(delivery_ids), "as_of": as_of},
               [r["segment_report_id"] for r in rows])
        return rows

    def peer_context(self, campaign_id: str, as_of: str, trace: list | None = None) -> dict:
        ads = self.ads_for_campaign(campaign_id, "peer")
        ad_ids = {a["ad_id"] for a in ads}
        deliveries = sorted(
            (dict(r) for r in self._tables["delivery_report"]
             if r["ad_id"] in ad_ids and r["delivery_date"] <= as_of),
            key=lambda r: id_number(r["delivery_id"]),
        )
        delivery_ids = [d["delivery_id"] for d in deliveries]
        scope_ids = sorted({d["scope_id"] for d in deliveries}, key=id_number)
        context = {
            "ads": ads,
            "deliveries": deliveries,
            "scopes": [dict(self._records[s]) for s in scope_ids],
            "outcomes": self.outcomes(delivery_ids, as_of),
            "secondaries": self.secondaries(delivery_ids, as_of),
        }
        report_ids = [r["report_id"] for key in ("outcomes", "secondaries")
                      for group in context[key].values() for r in group["history"]]
        _trace(trace, "peer_context", {"campaign_id": campaign_id, "as_of": as_of},
               [a["ad_id"] for a in ads] + delivery_ids + report_ids)
        return context

    # ---- for the evaluator ---------------------------------------------------

    def lookup(self, source_id: str, trace: list | None = None) -> dict | None:
        """A record of any type by its ID. An arm is addressed as 'ab-test_01/arm_01'."""
        record = self._find(source_id)
        _trace(trace, "lookup", {"source_id": source_id}, [source_id] if record else [])
        return record

    def _find(self, source_id: str) -> dict | None:
        if not isinstance(source_id, str):
            return None
        if source_id in self._records:
            return dict(self._records[source_id])
        if source_id in self._requests:
            return dict(self._requests[source_id])
        if source_id in self._briefs:
            return dict(self._briefs[source_id])
        if source_id in self._comparisons:
            return self._comparison(source_id)
        comparison_id, _, arm_id = source_id.partition("/")
        if arm_id and comparison_id in self._comparisons:
            rows = [r for r in self._comparisons[comparison_id] if r["arm_id"] == arm_id]
            if rows:
                return {"comparison_id": comparison_id, "arm_id": arm_id,
                        "delivery_ids": sorted((r["delivery_id"] for r in rows), key=id_number),
                        "reported_on": max(r["reported_on"] for r in rows)}
        return None

    def visible_at(self, source_id: str, as_of: str, trace: list | None = None) -> bool:
        """False for unknown IDs and records dated after as_of. Ad limits are dated by reported_on."""
        record = self._find(source_id)
        visible = False
        if record is not None:
            column = DATE_COLUMNS.get(source_id.split("/")[0].rsplit("_", 1)[0])
            visible = column is None or record[column] <= as_of
        _trace(trace, "visible_at", {"source_id": source_id, "as_of": as_of}, [source_id] if visible else [])
        return visible

    def hidden_after_cutoff(self, case_id: str, trace: list | None = None) -> dict:
        """IDs of this case's records that the cutoff excludes."""
        as_of = self._requests[case_id]["as_of"]
        scope_ids = [r["scope_id"] for r in self._scopes_by_case.get(case_id, [])]
        delivery_ids = [r["delivery_id"] for s in scope_ids for r in self._deliveries_by_scope.get(s, [])]

        def late(rows, column):
            return sorted((r[column] for r in rows if r["reported_on"] > as_of), key=id_number)

        hidden = {
            "outcome_reports": late((r for d in delivery_ids for r in self._outcomes.get(d, [])), "report_id"),
            "secondary_reports": late((r for d in delivery_ids for r in self._secondaries.get(d, [])), "report_id"),
            "ad_limits": late(self._limit_rows(scope_ids), "limit_id"),
        }
        _trace(trace, "hidden_after_cutoff", {"case_id": case_id}, [i for ids in hidden.values() for i in ids])
        return hidden
