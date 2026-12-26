"""Data layer: prices, point-in-time financial reports, and cninfo announcements.

Every fetch is cached under data/raw so experiments are reproducible offline.
Usage:
    python fetch_data.py --probe 688256      # quick check of every source for one stock
    python fetch_data.py                     # fetch everything for the universe
    python fetch_data.py --pdf               # also download announcement PDFs
"""
from __future__ import annotations

import argparse
import json
import time
import traceback
from pathlib import Path

import pandas as pd
import requests

import config as C

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}

# Report periods (cumulative, year-to-date) used for financial ground truth and context.
PERIODS = ["20241231", "20250331", "20250630", "20250930", "20251231",
           "20260331", "20260630", "20260930"]


def _cached(path: Path, fn, refresh=False):
    """Return cached DataFrame if present, else call fn() and cache to csv."""
    if path.exists() and not refresh:
        return pd.read_csv(path, dtype=str)
    df = fn()
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return pd.read_csv(path, dtype=str)


# --------------------------------------------------------------------------- prices
def fetch_prices(code: str, refresh=False) -> pd.DataFrame:
    import akshare as ak

    start, end = C.HISTORY_START.replace("-", ""), C.RESOLVE_END.replace("-", "")
    prefixed = ("sh" if code.startswith("6") else "sz") + code

    def get():
        # Sina first (East Money rate-limits aggressively), then Tencent, then East Money.
        sources = [
            lambda: ak.stock_zh_a_hist_sina(symbol=prefixed, period="daily", start_date=start,
                                            end_date=end, adjust="qfq"),
            lambda: ak.stock_zh_a_hist_tx(symbol=prefixed, start_date=start, end_date=end, adjust="qfq"),
            lambda: ak.stock_zh_a_hist_em(symbol=code, period="daily", start_date=start,
                                          end_date=end, adjust="qfq"),
        ]
        last = None
        for src in sources:
            try:
                df = src()
                if df is not None and len(df):
                    break
            except Exception as exc:
                last = exc
        else:
            raise last or RuntimeError("no price source returned data")
        df = df.rename(columns={"日期": "date", "开盘": "open", "收盘": "close",
                                "最高": "high", "最低": "low", "成交量": "volume",
                                "成交额": "amount", "涨跌幅": "pct_chg"})
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        df = df.sort_values("date")
        if "pct_chg" not in df:
            df["pct_chg"] = df["close"].astype(float).pct_change() * 100
        for col in ("volume", "amount"):
            if col not in df:
                df[col] = None
        return df[["date", "open", "close", "high", "low", "volume", "amount", "pct_chg"]]

    return _cached(C.RAW / "prices" / f"{code}.csv", get, refresh)


def fetch_benchmark(symbol: str, refresh=False) -> pd.DataFrame:
    import akshare as ak

    def get():
        df = ak.index_zh_daily_sina(symbol=symbol)
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df[(df["date"] >= C.HISTORY_START) & (df["date"] <= C.RESOLVE_END)]

    return _cached(C.RAW / "prices" / f"{symbol}.csv", get, refresh)


# ------------------------------------------------------------ financial reports (PIT)
def fetch_report_table(period: str, refresh=False) -> pd.DataFrame:
    """East Money 业绩报表 for all A-shares at one report period.

    Contains cumulative revenue / net profit / YoY / gross margin AND the
    vendor latest announcement date, which is NOT sufficient for point-in-time availability.
    """
    import akshare as ak
    return _cached(C.RAW / "yjbb" / f"{period}.csv", lambda: ak.stock_yjbb_em(date=period), refresh)


def fetch_forecast_table(period: str, refresh=False) -> pd.DataFrame:
    """East Money 业绩预告 for all A-shares at one report period."""
    import akshare as ak
    return _cached(C.RAW / "yjyg" / f"{period}.csv", lambda: ak.stock_yjyg_em(date=period), refresh)


def build_fundamentals(refresh=False) -> pd.DataFrame:
    """One row per (stock, period) with metrics + announcement date."""
    rows = []
    for period in PERIODS:
        try:
            df = fetch_report_table(period, refresh)
        except Exception as exc:  # period not yet published or API error
            print(f"  [yjbb] {period} failed: {type(exc).__name__}: {exc}")
            continue
        df = df[df["股票代码"].isin(C.UNIVERSE)]
        for _, r in df.iterrows():
            rows.append({
                "code": r["股票代码"], "period": period,
                "revenue": r.get("营业总收入-营业总收入"),
                "revenue_yoy": r.get("营业总收入-同比增长"),
                "net_profit": r.get("净利润-净利润"),
                "net_profit_yoy": r.get("净利润-同比增长"),
                "gross_margin": r.get("销售毛利率"),
                "eps": r.get("每股收益"),
                "announce_date": r.get("最新公告日期"),
            })
    out = pd.DataFrame(rows)
    from pit_dates import reconcile_vendor_dates
    docs = {}
    for code in C.UNIVERSE:
        a = fetch_announcements(code, refresh=False)
        docs[code] = [
            {"ann_id": r.ann_id, "title": r.title, "category": r.category,
             "url": r.url, "publish_date":str(r.publish_time)[:10]}
            for r in a.itertuples()
        ]
    reconciled = reconcile_vendor_dates(out, docs)
    # Never overwrite the frozen experiment vendor snapshot/date audit.
    # Refresh creates a candidate vendor dataset for explicit review.
    reconciled.to_csv(C.DATA / "fundamentals_refresh_candidate.csv", index=False, encoding="utf-8-sig")
    return reconciled



# --------------------------------------------------------------- cninfo announcements
CNINFO_QUERY = "http://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_PDF = "http://static.cninfo.com.cn/"
CATEGORIES = {
    "年报": "category_ndbg_szsh",
    "半年报": "category_bndbg_szsh",
    "一季报": "category_yjdbg_szsh",
    "三季报": "category_sjdbg_szsh",
    "业绩预告": "category_yjygjxz_szsh",
}


def cninfo_org_ids(refresh=False) -> dict[str, str]:
    path = C.RAW / "cninfo_orgid.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text("utf-8"))
    r = requests.get("http://www.cninfo.com.cn/new/data/szse_stock.json", headers=UA, timeout=30)
    r.raise_for_status()
    mapping = {x["code"]: x["orgId"] for x in r.json()["stockList"]}
    path.write_text(json.dumps(mapping, ensure_ascii=False), "utf-8")
    return mapping


def fetch_announcements(code: str, refresh=False) -> pd.DataFrame:
    path = C.RAW / "announcements" / f"{code}.csv"
    if path.exists() and not refresh:
        return pd.read_csv(path, dtype=str)
    org = cninfo_org_ids()[code]
    column = "sse" if code.startswith("6") else "szse"
    rows = []
    for cat_name, cat in CATEGORIES.items():
        page = 1
        while True:
            data = {"pageNum": page, "pageSize": 30, "column": column, "tabName": "fulltext",
                    "plate": "", "stock": f"{code},{org}", "searchkey": "", "secid": "",
                    "category": cat, "trade": "", "seDate": f"{C.HISTORY_START}~{C.END}",
                    "sortName": "", "sortType": "", "isHLtitle": "true"}
            r = requests.post(CNINFO_QUERY, data=data, headers=UA, timeout=30)
            r.raise_for_status()
            js = r.json()
            for a in js.get("announcements") or []:
                title = a["announcementTitle"].replace("<em>", "").replace("</em>", "")
                if "英文" in title or "摘要" in title and cat_name != "业绩预告":
                    continue  # keep full Chinese reports only
                rows.append({
                    "code": code, "category": cat_name, "ann_id": a["announcementId"],
                    "title": title,
                    "publish_time": pd.to_datetime(a["announcementTime"], unit="ms",
                                                   utc=True).tz_convert("Asia/Shanghai")
                                    .strftime("%Y-%m-%d %H:%M"),
                    "url": CNINFO_PDF + a["adjunctUrl"],
                })
            if not js.get("hasMore"):
                break
            page += 1
            time.sleep(0.5)
        time.sleep(0.5)
    df = pd.DataFrame(rows).drop_duplicates("ann_id").sort_values("publish_time")
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return pd.read_csv(path, dtype=str)


def download_pdf(url: str, ann_id: str) -> Path | None:
    path = C.PDF / f"{ann_id}.pdf"
    if path.exists() and path.stat().st_size > 1000:
        return path
    r = requests.get(url, headers=UA, timeout=60)
    if r.status_code != 200 or not r.content.startswith(b"%PDF"):
        return None
    path.write_bytes(r.content)
    return path


# ------------------------------------------------------------------------------ main
def probe(code: str):
    """Try every source for one stock and print a short summary."""
    steps = {
        "prices": lambda: fetch_prices(code, refresh=True),
        "benchmark sh000688": lambda: fetch_benchmark("sh000688", refresh=True),
        "yjbb 20260930": lambda: (lambda d: d[d["股票代码"] == code])(fetch_report_table("20260930")),
        "yjyg 20251231": lambda: (lambda d: d[d["股票代码"] == code])(fetch_forecast_table("20251231")),
        "announcements": lambda: fetch_announcements(code, refresh=True),
    }
    for name, fn in steps.items():
        t = time.time()
        try:
            df = fn()
            print(f"[OK]   {name:20s} rows={len(df):5d}  {time.time()-t:5.1f}s")
            print("       " + df.head(3).to_string(max_cols=8, max_colwidth=30).replace("\n", "\n       "))
        except Exception as exc:
            print(f"[FAIL] {name:20s} {type(exc).__name__}: {exc}")
            traceback.print_exc(limit=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", metavar="CODE")
    ap.add_argument("--pdf", action="store_true", help="download announcement PDFs")
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    if args.probe:
        return probe(args.probe)

    for sym in C.BENCHMARKS:
        print("benchmark", sym, len(fetch_benchmark(sym, args.refresh)))
    for code, meta in C.UNIVERSE.items():
        print(f"== {code} {meta['name']}")
        time.sleep(1.5)
        for name, fn in [("prices", fetch_prices), ("announcements", fetch_announcements)]:
            try:
                print(f"  {name}: {len(fn(code, args.refresh))} rows")
            except Exception as exc:
                print(f"  {name} FAILED: {type(exc).__name__}: {exc}")
        if args.pdf:
            ann = fetch_announcements(code)
            ok = sum(download_pdf(r.url, r.ann_id) is not None for r in ann.itertuples())
            print(f"  pdf: {ok}/{len(ann)}")
    fund = build_fundamentals(args.refresh)
    print("fundamentals rows:", len(fund))
    for period in PERIODS:
        try:
            fetch_forecast_table(period, args.refresh)
        except Exception as exc:
            print(f"  [yjyg] {period} failed: {type(exc).__name__}")


if __name__ == "__main__":
    main()
