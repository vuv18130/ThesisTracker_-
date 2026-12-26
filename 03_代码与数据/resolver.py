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

    Thresholds are derived strictly from the 2025Q3 baseline (announced Oct/Nov 2025,
    well before START=2026-01-01) so there is zero look-ahead bias.
    """
    stream = json.loads((C.EVENTS / f"{code}.json").read_text("utf-8"))
    fund = pd.read_csv(C.DATA / "first_disclosure.csv", dtype=str)
    fund = fund[fund["code"] == code].copy()
    base = _baseline_row(fund, "20250930")

    if base["announce_date"] > C.START:
        raise ValueError("基准财报尚未披露")

    # Cap anchors to economically meaningful ranges so extreme low-base effects
    # (e.g., 2025Q3 YoY > 2000% after a near-zero prior year) don't create trivial tasks.
    rev_anchor = _nice_pct(max(-30.0, min(80.0, float(base["revenue_yoy"]))), step=5.0)
    gm_anchor = _nice_pct(float(base["gross_margin"]), step=2.0)
    np_anchor = _nice_pct(max(-30.0, min(100.0, float(base["net_profit_yoy"]))), step=10.0)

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
            "resolve_date": resolve_date,
            "claim": f"{label} 累计归母净利润同比增速高于 {np_anchor:.1f}%",
        })

    # 2. Short-horizon relative return task after the baseline date & each 2026 event.
    bname = stream["benchmark_name"]
    bsym = stream["benchmark"]
    prices = pd.read_csv(C.RAW / "prices" / f"{code}.csv", dtype=str)
    all_dates = list(prices["date"])

    def resolve_20d_date(start_date: str) -> str | None:
        future = [d for d in all_dates if d >= start_date]
        return future[20] if len(future) > 20 else None

    for ev_id, start_date in [("BASE", stream["baseline_date"])] + [
        (e["event_id"], e["date"]) for e in stream["events"]
    ]:
        rdate = resolve_20d_date(start_date)
        if not rdate:
            continue
        tasks.append({
            "task_id": f"{code}-M-{ev_id}-EX20",
            "category": "market",
            "metric": "excess_ret_20d",
            "benchmark": bsym,
            "start_date": start_date,
            "op": ">",
            "threshold": 0.0,
            "resolve_date": rdate,
            "claim": f"自 {start_date} 起未来 20 个交易日相对{bname}超额收益为正",
        })
    return tasks


def active_tasks(tasks: list[dict], as_of: str) -> list[dict]:
    """Tasks that are NOT yet resolved at date as_of (strictly resolve_date > as_of).

    For market excess-return tasks, only expose the task whose start_date == as_of
    (or started earlier and still unresolved).
    """
    out = []
    for t in tasks:
        if t["resolve_date"] <= as_of:
            continue
        if t["category"] == "market" and t["start_date"] > as_of:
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
        if sub.iloc[0]['announce_date'] != task['resolve_date']:
            raise ValueError('财务数据版本与结算日期不匹配')
        val = float(sub.iloc[0][m])
        if not math.isfinite(val):
            raise ValueError('结算指标缺失')
    elif m == "excess_ret_20d":
        p = prices[prices["date"] >= task["start_date"]].copy()
        if len(p) <= 20:
            return {"task_id": task["task_id"], "resolved": False, "actual": None, "outcome": None}
        p["close"] = p["close"].astype(float)
        d0, d20 = p.iloc[0]["date"], p.iloc[20]["date"]
        if d20 != task["resolve_date"]:
            raise ValueError("行情日期与批次不符")
        sret = float(p.iloc[20]["close"] / p.iloc[0]["close"] - 1)
        b0 = bench[bench["date"] == d0]
        b20 = bench[bench["date"] == d20]
        if b0.empty or b20.empty:
            return {"task_id": task["task_id"], "resolved": False, "actual": None, "outcome": None}
        bret = float(float(b20.iloc[0]["close"]) / float(b0.iloc[0]["close"]) - 1)
        val = (sret - bret) * 100.0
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
    }


def resolve_all_for_stock(code: str, legacy=False, tasks=None) -> dict[str, dict]:
    if tasks is None:
        tasks = build_tasks(code)
    fund = pd.read_csv(C.DATA / ('legacy/fundamentals.csv' if legacy else 'first_disclosure.csv'), dtype=str)
    prices = pd.read_csv(C.RAW / "prices" / f"{code}.csv", dtype=str)
    stream = json.loads((C.event_dir(legacy) / f"{code}.json").read_text("utf-8"))
    if any(task.get('benchmark', stream['benchmark']) != stream['benchmark'] for task in tasks):
        raise ValueError('基准指数与实验批次不一致')
    bench = pd.read_csv(C.RAW / "prices" / f"{stream['benchmark']}.csv", dtype=str)
    return {t["task_id"]: resolve_task(t, fund, prices, bench) for t in tasks}


if __name__ == "__main__":
    for code in C.UNIVERSE:
        ts = build_tasks(code)
        res = resolve_all_for_stock(code)
        n_ok = sum(r["resolved"] for r in res.values())
        pos = sum(r["outcome"] for r in res.values() if r["resolved"])
        print(f"{code} {C.UNIVERSE[code]['name']:6s}  tasks={len(ts):2d}  resolved={n_ok:2d}  pos={pos:2d}")
