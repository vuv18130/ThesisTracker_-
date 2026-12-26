"""Frozen point-in-time event stream builder and TimeGate enforcement.

Usage:
    python events.py              # build data/events/{code}.json + sha256.txt
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

import config as C
import pdf_store as ps


def _price_snapshot(prices: pd.DataFrame, bench: pd.DataFrame, as_of: str) -> dict:
    p = prices[prices["date"] <= as_of].copy()
    if p.empty:
        return {}
    p["close"] = p["close"].astype(float)
    last = p.iloc[-1]
    snap = {"as_of_trade_date": last["date"], "close": round(float(last["close"]), 2)}
    if len(p) >= 21:
        ret20 = float(last["close"] / p.iloc[-21]["close"] - 1)
        snap["ret_20d"] = round(ret20 * 100, 2)
    b = bench[bench["date"] <= as_of].copy()
    if len(b) >= 21 and "ret_20d" in snap:
        b["close"] = b["close"].astype(float)
        bret20 = float(b.iloc[-1]["close"] / b.iloc[-21]["close"] - 1)
        snap["bench_ret_20d"] = round(bret20 * 100, 2)
    return snap


def _pit_fundamentals(fund: pd.DataFrame, as_of: str) -> list[dict]:
    """Return all financial periods strictly announced on or before as_of."""
    sub = fund[fund["announce_date"] <= as_of].sort_values("period")
    rows = []
    for r in sub.itertuples():
        prev_q = {'0630':'0331', '0930':'0630', '1231':'0930'}.get(r.period[4:])
        prev = next((x for x in sub.itertuples() if prev_q and x.period == r.period[:4]+prev_q), None)
        extra = {'source_ann_id': r.ann_id, 'source_pages': r.statement_pages}
        if prev:
            for k in ('revenue','net_profit'):
                value = float(getattr(r,k))-float(getattr(prev,k))
                previous = float(getattr(r,k+'_prior'))-float(getattr(prev,k+'_prior'))
                extra['quarter_'+k+'_yi'] = round(value / 1e8, 3)
                if previous:
                    extra['quarter_'+k+'_yoy_pct'] = round((value-previous)/abs(previous)*100, 2)
        rows.append({
            **extra,
            "period": r.period,
            "announce_date": r.announce_date,
            "revenue_yi": round(float(r.revenue) / 1e8, 2),
            "revenue_yoy_pct": round(float(r.revenue_yoy), 2),
            "net_profit_yi": round(float(r.net_profit) / 1e8, 2),
            "net_profit_yoy_pct": round(float(r.net_profit_yoy), 2),
            "gross_margin_pct": round(float(r.gross_margin), 2),
        })
    return rows


def build_stock_stream(code: str, *, frozen_only=False, statements=None) -> dict:
    meta = C.UNIVERSE[code]
    source = C.RAW / "announcements" / f"{code}.csv"
    if source.exists() and not frozen_only:
        ann = pd.read_csv(source, dtype=str)
    else:
        frozen = json.loads((C.DATA / 'legacy/events' / f'{code}.json').read_text('utf8'))
        docs = frozen['baseline_docs'] + [d for e in frozen['events'] for d in e['docs']]
        ann = pd.DataFrame(docs).rename(columns={'publish_date': 'publish_time'})
    ann["date"] = ann["publish_time"].str.slice(0, 10)
    # Remove duplicate HK-mirror annual report notice for SMIC.
    ann = ann[~ann["title"].str.contains("港股公告", na=False)].copy()
    ann = ann.sort_values(["date", "ann_id"])

    prices = pd.read_csv(C.RAW / "prices" / f"{code}.csv", dtype=str)
    bench_sym = "sh000688" if meta["board"] == "科创板" else "sh000300"
    bench = pd.read_csv(C.RAW / "prices" / f"{bench_sym}.csv", dtype=str)

    fund = statements if statements is not None else pd.read_csv(C.DATA / "first_disclosure.csv", dtype=str)
    fund = fund[fund["code"] == code].copy()

    dates = dict(zip(ann.ann_id, ann.date))
    if any(dates.get(row.ann_id) != row.announce_date for row in fund.itertuples()):
        raise ValueError(f'{code} 原始报表与事件日期不一致，请重新核查')

    # Baseline docs published strictly before START (2026-01-01).
    base_docs = [
        {"ann_id": r.ann_id, "category": r.category, "title": r.title,
         "publish_date": r.date, "url": r.url}
        for r in ann[ann["date"] < C.START].itertuples()
    ]

    # Group 2026 disclosures by announcement date (same-day reports become one event).
    e26 = ann[(ann["date"] >= C.START) & (ann["date"] <= C.END)]
    events = []
    for idx, (date, grp) in enumerate(e26.groupby("date", sort=True), 1):
        docs = [
            {"ann_id": r.ann_id, "category": r.category, "title": r.title,
             "publish_date": r.date, "url": r.url}
            for r in grp.itertuples()
        ]
        events.append({
            "event_id": f"{code}-E{idx:02d}",
            "date": date,
            "docs": docs,
            "fundamentals_pit": _pit_fundamentals(fund, date),
            "price_pit": _price_snapshot(prices, bench, date),
        })

    stream = {
        "code": code,
        "name": meta["name"],
        "segment": meta["segment"],
        "board": meta["board"],
        "benchmark": bench_sym,
        "benchmark_name": C.BENCHMARKS[bench_sym],
        "baseline_date": C.START,
        "baseline_docs": base_docs,
        "baseline_fundamentals": _pit_fundamentals(fund, C.START),
        "baseline_price": _price_snapshot(prices, bench, C.START),
        "events": events,
    }
    return stream


class TimeGate:
    """Enforces strict point-in-time access to announcement PDFs."""

    def __init__(self, stream: dict):
        self.code = stream["code"]
        self.docs: dict[str, dict] = {}
        for d in stream["baseline_docs"]:
            self.docs[str(d["ann_id"])] = d
        for ev in stream["events"]:
            for d in ev["docs"]:
                self.docs[str(d["ann_id"])] = d

    def visible_docs(self, as_of: str) -> list[dict]:
        return [d for d in self.docs.values() if d["publish_date"] <= as_of]

    def _check(self, ann_id: str, as_of: str) -> dict | str:
        d = self.docs.get(str(ann_id))
        if d is None:
            return f"unknown ann_id: {ann_id}"
        if d["publish_date"] > as_of:
            return "BLOCKED by TimeGate: 当前不可见"
        return d

    def digest(self, ann_id: str, as_of: str, max_chars: int = 3200) -> list[dict] | str:
        d = self._check(ann_id, as_of)
        if isinstance(d, str):
            return d
        return ps.make_digest(self.code, d["ann_id"], d["publish_date"], d["title"], max_chars)

    def search(self, ann_id: str, query: str, as_of: str, limit: int = 4) -> list[dict] | str:
        d = self._check(ann_id, as_of)
        if isinstance(d, str):
            return d
        return ps.search_doc(self.code, d["ann_id"], query, d["publish_date"], d["title"], limit)

    def page(self, ann_id: str, page: int, as_of: str) -> list[dict] | str:
        d = self._check(ann_id, as_of)
        if isinstance(d, str):
            return d
        return ps.read_doc_page(self.code, d["ann_id"], page, d["publish_date"], d["title"])


def build_all() -> dict[str, str]:
    digests = {}
    for code in C.UNIVERSE:
        stream = build_stock_stream(code)
        path = C.EVENTS / f"{code}.json"
        raw = json.dumps(stream, ensure_ascii=False, indent=2).encode("utf-8")
        path.write_bytes(raw)
        digests[code] = hashlib.sha256(raw).hexdigest()
        print(f"{code} {stream['name']:6s}  base_docs={len(stream['baseline_docs'])}  "
              f"events={len(stream['events'])}  dates={[e['date'] for e in stream['events']]}")
    sha_lines = [f"{h}  {c}.json" for c, h in sorted(digests.items())]
    (C.EVENTS / "sha256.txt").write_text("\n".join(sha_lines) + "\n", "utf-8")
    return digests


if __name__ == "__main__":
    build_all()
