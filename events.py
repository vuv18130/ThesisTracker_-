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
    """Archived stock prices were retrospectively forward adjusted.

    Do not send their absolute price or derived return numbers to the predictor:
    the archived data do not establish historical adjustment-factor vintages.
    """
    p = prices[prices["date"] <= as_of].sort_values("date")
    return {"as_of_trade_date": str(p.iloc[-1]["date"]) if len(p) else None,
            "status": "numeric_market_context_omitted_unverified_adjustment_vintage"}


def _pit_fundamentals(fund: pd.DataFrame, as_of: str) -> list[dict]:
    """Expose only values traced to the first periodic report.

    A date-corrected vendor snapshot is not the first published value. Missing
    verification fields remain missing, not zero.
    """
    sub = fund[fund["announce_date"] <= as_of].sort_values("period")
    rows = []
    keys = {"revenue": ("revenue_yi", 1e8), "revenue_yoy": ("revenue_yoy_pct", 1),
            "net_profit": ("net_profit_yi",1e8), "net_profit_yoy": ("net_profit_yoy_pct",1),
            "gross_margin": ("gross_margin_pct",1)}
    for _, r in sub.iterrows():
        vals = {}
        for metric, (field, scale) in keys.items():
            value = r.get(metric+"_verified", "")
            if pd.notna(value) and str(value).strip():
                vals[field] = round(float(value) / scale, 2)
        if vals:
            rows.append({"period": r["period"],"announce_date": r["announce_date"],
                         "ann_id":r.get("first_report_ann_id",""), **vals,
                         "value_source":"first_report_pdf_verified_fields"})
    return rows


def build_stock_stream(code: str) -> dict:
    meta = C.UNIVERSE[code]
    ann = pd.read_csv(C.RAW / "announcements" / f"{code}.csv", dtype=str)
    ann["date"] = ann["publish_time"].str.slice(0, 10)
    # Remove duplicate HK-mirror annual report notice for SMIC.
    ann = ann[~ann["title"].str.contains("港股公告", na=False)].copy()
    ann = ann.sort_values(["date", "ann_id"])

    prices = pd.read_csv(C.RAW / "prices" / f"{code}.csv", dtype=str)
    bench_sym = "sh000688" if meta["board"] == "科创板" else "sh000300"
    bench = pd.read_csv(C.RAW / "prices" / f"{bench_sym}.csv", dtype=str)

    fund = pd.read_csv(C.DATA / "fundamentals.csv", dtype=str)
    fund = fund[fund["code"] == code].copy()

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
            return f"BLOCKED by TimeGate: {ann_id} published {d['publish_date']} > {as_of}"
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
    if (C.DATA / "legacy_v1" / "events").is_dir() or (C.ROOT / "legacy_v1" / "data" / "events").is_dir():
        from freeze_v2 import rebuild
        rebuild()
        return dict(line.split()[::-1] for line in (C.EVENTS / "sha256.txt").read_text("utf-8").splitlines())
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
