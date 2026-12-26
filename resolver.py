"""Falsifiable prediction task generator & pure-program Resolver (no LLM)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

import config as C


def _nice_pct(val: float, step: float = 5.0) -> float:
    return round(round(val / step) * step, 1)


def _baseline_row(fund: pd.DataFrame, period: str = "20250930") -> pd.Series:
    sub = fund[fund["period"] == period]
    if sub.empty:
        raise ValueError(f"missing baseline period {period}")
    return sub.iloc[0]


def build_tasks(code: str) -> list[dict]:
    """Generate the fixed, apples-to-apples set of falsifiable tasks for one stock.

    Thresholds follow the original Q3-anchor design using first-release verified values
    where available. Unverified legacy anchors are explicitly tagged.
    """
    stream = json.loads((C.EVENTS / f"{code}.json").read_text("utf-8"))
    fund = pd.read_csv(C.DATA / "fundamentals.csv", dtype=str)
    fund = fund[fund["code"] == code].copy()
    base = _baseline_row(fund, "20250930")

    # Use only first-release verified values for baseline anchors where available.
    # Any legacy anchor fallback is explicitly a retrospective design choice.
    def anchor(metric):
        v = base.get(metric+"_verified", "")
        if pd.notna(v) and str(v).strip():
            return float(v), "first_report_pdf_verified"
        return float(base[metric]), "legacy_design_vendor_snapshot_unverified"
    rev, rev_source = anchor("revenue_yoy")
    gm, gm_source = anchor("gross_margin")
    np_, np_source = anchor("net_profit_yoy")

    # Cap anchors to economically meaningful ranges so extreme low-base effects
    # (e.g., 2025Q3 YoY > 2000% after a near-zero prior year) don't create trivial tasks.
    rev_anchor = _nice_pct(max(-30.0, min(80.0, rev)), step=5.0)
    gm_anchor = _nice_pct(gm, step=2.0)
    np_anchor = _nice_pct(max(-30.0, min(100.0, np_)), step=10.0)

    tasks: list[dict] = []
    # 1. Fundamental milestones across 2026Q1 / 2026H1 / 2026Q3.
    for period, label in [("20260331", "2026Q1"), ("20260630", "2026H1"), ("20260930", "2026Q3")]:
        row = fund[fund["period"] == period].iloc[0]
        resolve_date = str(row["announce_date"])
        tasks.append({
            "task_id": f"{code}-F-{period}-REV",
            "category": "fundamental",
            "metric": "revenue_yoy",
            "period": period,
            "op": ">",
            "threshold": rev_anchor,
            "threshold_source": rev_source,
            "resolve_date": resolve_date,
            "claim": f"{label} 累计营业收入同比增速高于 {rev_anchor:.1f}%",
        })
        tasks.append({
            "task_id": f"{code}-F-{period}-GM",
            "category": "fundamental",
            "metric": "gross_margin",
            "period": period,
            "op": ">",
            "threshold": gm_anchor,
            "threshold_source": gm_source,
            "resolve_date": resolve_date,
            "claim": f"{label} 累计销售毛利率高于 {gm_anchor:.1f}%",
        })
        tasks.append({
            "task_id": f"{code}-F-{period}-NP",
            "category": "fundamental",
            "metric": "net_profit_yoy",
            "period": period,
            "op": ">",
            "threshold": np_anchor,
            "threshold_source": np_source,
            "resolve_date": resolve_date,
            "claim": f"{label} 累计归母净利润同比增速高于 {np_anchor:.1f}%",
        })

    # 2. Short-horizon relative return task after the baseline date & each 2026 event.
    bname = stream["benchmark_name"]
    bsym = stream["benchmark"]
    prices = pd.read_csv(C.RAW / "prices" / f"{code}.csv", dtype=str)
    bench = pd.read_csv(C.RAW / "prices" / f"{bsym}.csv", dtype=str)
    for ev_id, origin_date in [("BASE", stream["baseline_date"])] + [
        (e["event_id"], e["date"]) for e in stream["events"]
    ]:
        window = market_window(origin_date, prices, bench)
        entry, exit_date = window if window else (None, None)
        tasks.append({
            "task_id": f"{code}-M-{ev_id}-EX20",
            "category": "market",
            "metric": "excess_ret_20d",
            "benchmark": bsym,
            "start_date": origin_date,
            "entry_date": entry,
            "op": ">",
            "threshold": 0.0,
            "resolve_date": exit_date,
            "market_entry_rule": "first common trading session close strictly after disclosure date; 20 benchmark sessions thereafter",
            "claim": f"自 {origin_date} 后首个共同交易日收盘至20个基准交易日后相对{bname}超额收益为正",
        })
    return tasks


def market_window(origin_date: str, prices: pd.DataFrame, bench: pd.DataFrame) -> tuple[str,str] | None:
    """Use an ex-post recorded common session to settle, not to inform forecast.

    Exit is exactly 20 benchmark trading sessions after the entry. No rolling
    substitution at exit when a stock is suspended: resolver marks unresolved.
    """
    price_dates = set(prices["date"].astype(str))
    dates = sorted(set(bench["date"].astype(str)))
    entry_idx = next((i for i,d in enumerate(dates) if d > origin_date and d in price_dates),None)
    if entry_idx is None or entry_idx+20 >= len(dates):
        return None
    return dates[entry_idx],dates[entry_idx+20]


PUBLIC_TASK_KEYS = ("task_id","category","metric","period","op","threshold",
                    "benchmark","start_date","claim","market_entry_rule")
def public_tasks(tasks: list[dict]) -> list[dict]:
    """Remove actual future announcement/entry/settlement dates and labels."""
    return [{k:t[k] for k in PUBLIC_TASK_KEYS if k in t} for t in tasks]


def active_tasks(tasks: list[dict], as_of: str) -> list[dict]:
    """A fundamental prediction may update until release; market forecast once."""
    out = []
    for t in tasks:
        if t.get("resolve_date") is not None and t["resolve_date"] <= as_of:
            continue
        if t["category"] == "market" and t["start_date"] != as_of:
            continue
        out.append(t)
    return out


def resolve_task(task: dict, fund: pd.DataFrame, prices: pd.DataFrame,
                 bench: pd.DataFrame) -> dict:
    """Resolve one falsifiable task deterministically using realized data."""
    m = task["metric"]
    thr = float(task["threshold"])
    if m in ("revenue_yoy", "net_profit_yoy", "gross_margin"):
        sub = fund[(fund["code"] == task["task_id"].split("-")[0]) & (fund["period"] == task["period"])]
        if sub.empty:
            return {"task_id": task["task_id"], "resolved": False, "actual": None, "outcome": None}
        value = sub.iloc[0].get(m+"_verified", "")
        verified = pd.notna(value) and bool(str(value).strip())
        val = float(value if verified else sub.iloc[0][m])
        label_source = "first_report_pdf_verified" if verified else "vendor_snapshot_unverified"
    elif m == "excess_ret_20d":
        d0, d20 = task["entry_date"], task["resolve_date"]
        if d0 is None or d20 is None:
            return {"task_id":task["task_id"],"resolved":False,"actual":None,"outcome":None,"resolve_date":d20}
        p0 = prices[prices["date"] == d0]; p20=prices[prices["date"] == d20]
        b0 = bench[bench["date"] == d0]; b20=bench[bench["date"] == d20]
        if any(x.empty for x in (p0,p20,b0,b20)):
            return {"task_id":task["task_id"],"resolved":False,"actual":None,"outcome":None,"resolve_date":d20}
        sret = float(p20.iloc[0]["close"])/float(p0.iloc[0]["close"])-1
        bret = float(b20.iloc[0]["close"])/float(b0.iloc[0]["close"])-1
        val = (sret-bret)*100.0
        label_source = "archived_forward_adjusted_price_proxy"
    else:
        raise ValueError(f"unknown metric: {m}")

    outcome = int(val > thr) if task["op"] == ">" else int(val < thr)
    return {
        "task_id": task["task_id"],
        "resolved": True,
        "actual": round(val, 4),
        "threshold": thr,
        "outcome": outcome,
        "resolve_date": task["resolve_date"],
        "label_source": label_source,
    }


def resolve_all_for_stock(code: str) -> dict[str, dict]:
    tasks = build_tasks(code)
    fund = pd.read_csv(C.DATA / "fundamentals.csv", dtype=str)
    prices = pd.read_csv(C.RAW / "prices" / f"{code}.csv", dtype=str)
    stream = json.loads((C.EVENTS / f"{code}.json").read_text("utf-8"))
    bench = pd.read_csv(C.RAW / "prices" / f"{stream['benchmark']}.csv", dtype=str)
    return {t["task_id"]: resolve_task(t, fund, prices, bench) for t in tasks}


if __name__ == "__main__":
    for code in C.UNIVERSE:
        ts = build_tasks(code)
        res = resolve_all_for_stock(code)
        n_ok = sum(r["resolved"] for r in res.values())
        pos = sum(r["outcome"] for r in res.values() if r["resolved"])
        print(f"{code} {C.UNIVERSE[code]['name']:6s}  tasks={len(ts):2d}  resolved={n_ok:2d}  pos={pos:2d}")
