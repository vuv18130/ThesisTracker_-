"""Date reconciliation from archived official-disclosure metadata.

A date match establishes document availability, not metric vintage integrity.
Every vendor value remains unverified until compared against the original PDF.
"""
from __future__ import annotations
import json
import re
from pathlib import Path
import pandas as pd

PERIODS = ("20241231", "20250331", "20250630", "20250930", "20251231",
           "20260331", "20260630", "20260930")
CATEGORIES = {"1231": "年报", "0331": "一季报", "0630": "半年报", "0930": "三季报"}

def identify_period(title: str, category: str) -> str | None:
    """Strict periodic report match, excludes forecasts/summary/revision titles."""
    if category not in CATEGORIES.values():
        return None
    if re.search("摘要|更正|修订|更新|补充|港股公告|英文|业绩快报|业绩预告|取消", title):
        return None
    years = re.findall(r"(20\d{2})\s*年", title)
    if len(set(years)) != 1:
        return None
    year = years[0]
    end = next(k for k,v in CATEGORIES.items() if v==category)
    expressions = {"1231":"年度报告", "0331":"(?:第一季度|一季度)报告",
                   "0630":"半年度报告", "0930":"(?:第三季度|三季度)报告"}
    if not re.search(expressions[end], title):
        return None
    return year+end

def frozen_docs(events_dir: Path) -> dict[str,list[dict]]:
    out = {}
    for f in sorted(events_dir.glob("*.json")):
        s = json.loads(f.read_text("utf-8"))
        if "code" not in s or "baseline_docs" not in s:
            continue
        out[s["code"]] = s["baseline_docs"] + [d for e in s["events"] for d in e["docs"]]
    return out

def reconcile_vendor_dates(fund: pd.DataFrame, docs: dict[str,list[dict]]) -> pd.DataFrame:
    """Require exactly one earliest available matching original-report metadata row.

    Values are preserved unchanged; vendor "latest announcement" never grants PIT
    availability. A PDF comparison may later populate per-metric verification fields.
    """
    out = fund.copy()
    out["vendor_latest_announcement_date"] = out.get("vendor_latest_announcement_date", out["announce_date"])
    for col in ("first_report_ann_id","first_report_title","first_report_url","date_source","value_status",
                "revenue_verified","revenue_yoy_verified","net_profit_verified","net_profit_yoy_verified","gross_margin_verified"):
        if col not in out.columns:
            out[col] = ""
    for i, row in out.iterrows():
        pool = [d for d in docs.get(str(row["code"]),[]) if identify_period(d["title"],d["category"])==str(row["period"])]
        if not pool:
            raise ValueError(f"No original periodic-report metadata: {row['code']} / {row['period']}")
        pool.sort(key=lambda d: (d["publish_date"],str(d["ann_id"])))
        selected = pool[0]
        # Repeated IDs across archive are fine; ambiguous same-date originals are not.
        ties = {str(d["ann_id"]) for d in pool if d["publish_date"]==selected["publish_date"]}
        if len(ties)>1:
            raise ValueError(f"Ambiguous earliest report: {row['code']} / {row['period']}")
        if selected["publish_date"] < f"{row['period'][:4]}-{row['period'][4:6]}-{row['period'][6:]}":
            raise ValueError("report before period end")
        out.at[i,"announce_date"]=selected["publish_date"]
        out.at[i,"first_report_ann_id"]=str(selected["ann_id"])
        out.at[i,"first_report_title"]=selected["title"]
        out.at[i,"first_report_url"]=selected["url"]
        out.at[i,"date_source"]="archived_cninfo_original_report_title_category_ann_id"
        if not str(row.get("value_status","")).strip() or str(row.get("value_status","")).lower()=="nan":
            out.at[i,"value_status"]="vendor_snapshot_not_verified_against_first_pdf"
    return out
