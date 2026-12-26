"""Generate an offline ThesisTracker replay. Uses Python standard library only.

From repository root:
  python build_offline_demo.py
Explicit source paths:
  python build_offline_demo.py --legacy-runs legacy_v1/runs --legacy-data legacy_v1/data
Optional V2 inputs (never scored together with V1):
  python build_offline_demo.py --v2-runs runs --v2-labels outputs/v2_labels.json
Labels JSON: {task_id: {actual, outcome, resolve_date, resolved}}.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date
from functools import lru_cache
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


@lru_cache(maxsize=32)
def legacy_market(path):
    return [(v["date"], float(v["close"])) for v in read_csv(path)]


def legacy_label(task: dict, code: str, data: Path, fund: dict) -> dict:
    """Replicate v1 settlement only; do not use for prospective evaluation."""
    metric = task.get("metric")
    resolve_date = task.get("resolve_date")
    value = None
    if metric in {"revenue_yoy", "net_profit_yoy", "gross_margin"}:
        row = fund.get((code, task["period"]))
        if row and row.get(metric):
            value = float(row[metric])
    elif metric == "excess_ret_20d":
        raw = data / "raw" / "prices"
        stock = [(d, p) for d, p in legacy_market(raw / f"{code}.csv") if d >= task["start_date"]]
        benchmark = dict(legacy_market(raw / f"{task['benchmark']}.csv"))
        if len(stock) >= 21 and stock[0][0] in benchmark and stock[20][0] in benchmark:
            d0, p0 = stock[0]
            d1, p1 = stock[20]
            value = ((p1 / p0) - (benchmark[d1] / benchmark[d0])) * 100
    if value is None or not math.isfinite(value):
        return {"resolved": False}
    threshold = float(task["threshold"])
    value_true = value > threshold if task["op"] == ">" else value < threshold
    return {"resolved": True, "resolve_date": resolve_date, "actual": round(value, 4), "outcome": int(value_true)}


def is_day(value) -> bool:
    try:
        return isinstance(value, str) and str(date.fromisoformat(value)) == value
    except ValueError:
        return False


def is_prob(value) -> bool:
    return type(value) in (float, int) and math.isfinite(value) and 0 <= value <= 1


def cohort(runs_dir: Path, *, legacy_data: Path | None = None, labels=None, evidence_status=None) -> dict:
    legacy = legacy_data is not None
    fund = {(r["code"], r["period"]): r for r in read_csv(legacy_data / "fundamentals.csv")} if legacy else {}
    data = {"name": "历史 V1 归档回放" if legacy else "V2 独立运行档案", "legacy": legacy, "runs": {}, "stocks": {}}
    evidence_status = evidence_status or {}
    for p in sorted(runs_dir.glob("*/*/result.json")):
        res = read_json(p)
        if not isinstance(res, dict):
            raise ValueError(f"Invalid result: {p}")
        run = p.parent.parent.name
        code = str(res["code"])
        group = data["runs"].setdefault(run, {
            "mode": res.get("mode") or run, "model": res.get("model") or "unknown", "stocks": 0,
            "calls": 0, "tokens": 0, "mock": False,
        })
        group["stocks"] += 1
        group["mock"] = group["mock"] or bool(res.get("mock") or res.get("synthetic")) or ("mock" in group["model"].lower()) or ("mock" in run.lower())
        usage = res.get("usage") or {}
        group["calls"] += int(usage.get("calls", 0))
        group["tokens"] += int(usage.get("total_tokens", 0) or (usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)))
        stock = data["stocks"].setdefault(code, {"name": res["name"], "tasks": {}, "evidence": {}})
        for task in res["tasks"]:
            tid = task["task_id"]
            label = legacy_label(task, code, legacy_data, fund) if legacy else (labels or {}).get(tid, {"resolved": False})
            if not isinstance(label, dict):
                raise ValueError(f"Invalid label: {tid}")
            if not is_day(label.get("resolve_date")):
                label = {"resolved": False}
            meta = {"claim": str(task["claim"]), "category": task["category"], "label": label, "history": {}}
            existing = stock["tasks"].setdefault(tid, meta)
            if (existing["claim"], existing["label"]) != (meta["claim"], meta["label"]):
                raise ValueError(f"Task schema or truth conflict in {p}: {tid}")
        cited = res.get("cited_evidence", {})
        stock["evidence"][run] = {
            eid: {**item, "source_status": evidence_status.get(eid)} for eid, item in cited.items()
        }
        for row in res["history"]:
            tid = row["task_id"]
            if tid not in stock["tasks"] or not is_day(row.get("as_of")) or not is_prob(row.get("prob")):
                raise ValueError(f"Invalid prediction record in {p}: {tid}")
            stock["tasks"][tid]["history"].setdefault(run, []).append(row)
    if not data["runs"]:
        raise ValueError(f"No */*/result.json under {runs_dir}")
    for stock in data["stocks"].values():
        for task in stock["tasks"].values():
            for run, rows in task["history"].items():
                rows.sort(key=lambda row: row["as_of"])
    return data


def payload_text(value: dict) -> str:
    # JSON-in-script must protect against strings containing HTML end tags.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def make_html(cohorts: list[dict]) -> str:
    template = (ROOT / "demo_template.html").read_text(encoding="utf-8")
    marker = "<!-- EMBEDDED_REPLAY_DATA -->"
    if template.count(marker) != 1:
        raise ValueError("Invalid replay template")
    return template.replace(marker, payload_text({"cohorts": cohorts}), 1)


def find_legacy(root=ROOT):
    candidates = [
        (root / "legacy_v1" / "runs", root / "legacy_v1" / "data"),
        (root.parent / "legacy_v1" / "runs", root.parent / "legacy_v1" / "data"),
        (root / "legacy" / "runs", root / "legacy" / "data"),
        (root.parent / "legacy" / "runs", root.parent / "legacy" / "data"),
        (root.parent / "02_实验结果与图表" / "runs", root / "data"),
    ]
    return next(((r, d) for r, d in candidates if any(r.glob("*/*/result.json")) and (d / "fundamentals.csv").exists()), (None, None))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-runs", type=Path)
    parser.add_argument("--legacy-data", type=Path)
    parser.add_argument("--v2-runs", type=Path)
    parser.add_argument("--v2-labels", type=Path)
    parser.add_argument("--evidence-status", type=Path, help="JSON mapping evidence IDs to independent source audit status (legacy)")
    parser.add_argument("--output", type=Path, default=ROOT / "ThesisTracker_离线回放.html")
    args = parser.parse_args(argv)
    if bool(args.legacy_runs) != bool(args.legacy_data):
        parser.error("--legacy-runs and --legacy-data must be supplied together")
    runs, data = (args.legacy_runs, args.legacy_data) if args.legacy_runs else find_legacy()
    cohorts = []
    if runs and data:
        cohorts.append(cohort(runs, legacy_data=data, evidence_status=read_json(args.evidence_status) if args.evidence_status else None))
    if args.v2_runs:
        cohorts.append(cohort(args.v2_runs, labels=read_json(args.v2_labels) if args.v2_labels else None))
    if not cohorts:
        parser.error("No replay source found; supply --legacy-runs and --legacy-data, or --v2-runs.")
    args.output.write_text(make_html(cohorts), encoding="utf-8")
    print(f"{args.output}: {len(cohorts)} cohort(s); {args.output.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
