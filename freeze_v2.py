"""Create V2 from archived official disclosure metadata without refetching data.

Only read legacy sources; write a distinct V2 data/event set. Missing/ambiguous
report titles fail closed. Archive includes provider snapshots, not first-release values.
"""
from pathlib import Path
import hashlib
import json
import pandas as pd
import config as C
from pit_dates import frozen_docs, reconcile_vendor_dates
from events import _pit_fundamentals, _price_snapshot

def rebuild() -> None:
    legacy = C.DATA / "legacy_v1"
    if not legacy.is_dir():
        legacy = C.ROOT / "legacy_v1" / "data"
    source = legacy/"events"
    docs = frozen_docs(source)
    vendor = pd.read_csv(legacy/"fundamentals.csv",dtype=str).fillna("")
    fund = reconcile_vendor_dates(vendor,docs)
    # Preserve explicitly reviewed metric values/statuses when rebuilding. The
    # separate review CSV is the authority, never an unlabelled edited vendor file.
    reviewed = C.DATA/"verified_metrics.csv"
    if reviewed.exists():
        vf=pd.read_csv(reviewed,dtype=str).fillna("")
        for _,r in vf.iterrows():
            key=(fund.code==r.code)&(fund.period==r.period)&(fund.first_report_ann_id==r.ann_id)
            if key.sum()!=1 or r.metric not in {"revenue","revenue_yoy","net_profit","net_profit_yoy","gross_margin"}:
                raise ValueError("invalid verification record")
            fund.loc[key,r.metric+"_verified"]=r.verified_value
        cols=[m+"_verified" for m in ("revenue","revenue_yoy","net_profit","net_profit_yoy","gross_margin")]
        fund.loc[fund[cols].ne("").any(axis=1),"value_status"]="partially_or_fully_verified_pdf_fields_only"
    fund.to_csv(C.DATA/"fundamentals.csv",index=False, encoding="utf-8-sig")
    changes=int((fund.announce_date!=fund.vendor_latest_announcement_date).sum())
    for fn in sorted(source.glob("*.json")):
        stream=json.loads(fn.read_text("utf-8")); code=stream["code"]
        sub=fund[fund.code==code]; prices=pd.read_csv(C.RAW/"prices"/f"{code}.csv",dtype=str)
        bench=pd.read_csv(C.RAW/"prices"/f"{stream['benchmark']}.csv",dtype=str)
        stream["dataset_version"]=C.DATASET_VERSION
        stream["fundamental_input_policy"]="first_release_pdf_verified_values_only"
        stream["price_input_policy"]="exclude_full_sample_forward_adjusted_numeric_prices"
        stream["disclosure_time_policy"]="archive_date_only; market starts next trading session close"
        stream["baseline_fundamentals"]=_pit_fundamentals(sub,stream["baseline_date"])
        stream["baseline_price"]=_price_snapshot(prices,bench,stream["baseline_date"])
        for event in stream["events"]:
            event["fundamentals_pit"]=_pit_fundamentals(sub,event["date"])
            event["price_pit"]=_price_snapshot(prices,bench,event["date"])
        (C.EVENTS/fn.name).write_text(json.dumps(stream,ensure_ascii=False,indent=2),"utf-8")
    paths=sorted(C.EVENTS.glob("*.json"))
    (C.EVENTS/"sha256.txt").write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in paths),"utf-8")
    meta={"dataset_version":C.DATASET_VERSION,
          "vendor_rows":len(fund),"corrected_date_rows":changes,
          "events":sum(len(json.loads(p.read_text("utf-8"))["events"]) for p in paths),
          "report_date_source":"original report IDs/titles/date in frozen CNINFO metadata",
          "verified_numeric_fields":int(sum(fund[c].ne("").sum() for c in fund if c.endswith("_verified"))),
          "numeric_policy":"use verified PDF metric fields only in predictor; labels use verified field where available, otherwise preserved vendor snapshot explicitly provisional",
          "price_source":"archived retrospectively forward-adjusted stock prices, benchmark closing index",
          "price_context":"exclude retrospective price and return numbers from predictor",
          "price_label":"closed historical conditional price difference, not executable strategy or dividend-correct total return; raw PIT trade quotes needed for trade results",
          "task_thresholds":"historical V1 design thresholds kept; baseline sources audited individually; explicit provenance and verification status in task",
          "legacy":"data/legacy_v1 (or legacy_v1/data) keeps original vendor dates and streams; score old runs with original code",
          "data_hashes":{str(p.relative_to(C.DATA)):hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in (sorted((C.RAW/"prices").glob("*.csv")) +
                                   [C.DATA/"fundamentals.csv", C.EVENTS/"sha256.txt"] +
                                   ([reviewed] if reviewed.exists() else []))}}
    (C.DATA/"manifest_v2.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n","utf-8")
    print(json.dumps(meta,ensure_ascii=False,indent=2))

if __name__=="__main__":
    rebuild()
