"""Offline regression tests for frozen V2 data and evaluation windows."""
import hashlib
import json
import unittest
from pathlib import Path
import pandas as pd
import config as C
from events import _pit_fundamentals, _price_snapshot, TimeGate
from pit_dates import frozen_docs, identify_period, reconcile_vendor_dates
from resolver import active_tasks, build_tasks, market_window, public_tasks, resolve_task, resolve_all_for_stock

class DataRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fund = pd.read_csv(C.DATA/"fundamentals.csv",dtype=str).fillna("")
    def test_title_period(self):
        self.assertEqual(identify_period("某公司2025年第三季度报告","三季报"),"20250930")
        self.assertIsNone(identify_period("2025年三季报更正公告","三季报"))
        self.assertIsNone(identify_period("2025年年度业绩预告","年报"))
    def test_original_report_dates(self):
        self.assertEqual(len(self.fund),64)
        self.assertEqual(int((self.fund.announce_date!=self.fund.vendor_latest_announcement_date).sum()),32)
        docs=frozen_docs(C.EVENTS)
        for _,row in self.fund.iterrows():
            m=[d for d in docs[row.code] if d["ann_id"]==row.first_report_ann_id]
            self.assertEqual(len(m),1)
            self.assertEqual(m[0]["publish_date"],row.announce_date)
            self.assertEqual(identify_period(m[0]["title"],m[0]["category"]),row.period)
            if row.period<="20250930":self.assertLess(row.announce_date,C.START)
    def test_verified_only(self):
        f=pd.DataFrame([dict(period="20260131",announce_date="2026-02-01",revenue="123",revenue_verified="",net_profit_verified=""),dict(period="20260131",announce_date="2026-02-02",revenue="456",revenue_verified="456",first_report_ann_id="doc")])
        self.assertEqual(_pit_fundamentals(f,"2026-02-01"),[])
        self.assertEqual(len(_pit_fundamentals(f,"2026-02-02")),1)
        self.assertEqual(_pit_fundamentals(f,"2026-01-01"),[])
    def test_market_context(self):
        prices=pd.DataFrame({"date":["2026-01-01","2026-01-05"],"close":[123,456]})
        snap=_price_snapshot(prices,prices,"2026-01-02")
        self.assertEqual(snap["as_of_trade_date"],"2026-01-01")
        self.assertNotIn("close",snap);self.assertNotIn("ret_20d",snap)
    def test_market_window_and_missing_exit(self):
        dates=pd.date_range("2026-01-02",periods=23).strftime("%Y-%m-%d").tolist()
        b=pd.DataFrame({"date":dates,"close":[100+i for i in range(23)]})
        p=b.iloc[1:].copy()
        start,end=market_window(dates[0],p,b)
        self.assertEqual(start,dates[1]);self.assertEqual(end,dates[21])
        t=dict(task_id="X-M-BASE-EX20",category="market",metric="excess_ret_20d",threshold=0,op=">",start_date=dates[0],entry_date=start,resolve_date=end)
        self.assertTrue(resolve_task(t,pd.DataFrame(),p,b)["resolved"])
        self.assertFalse(resolve_task(t,pd.DataFrame(),p[p.date!=end],b)["resolved"])
        self.assertEqual(active_tasks([t],dates[0]),[t]);self.assertEqual(active_tasks([t],dates[1]),[])
        self.assertEqual(market_window(dates[-1],p,b),None)
        unresolved=dict(t,entry_date=None,resolve_date=None)
        self.assertFalse(resolve_task(unresolved,pd.DataFrame(),p,b)["resolved"])
        self.assertEqual(active_tasks([unresolved],dates[0]),[unresolved])
    def test_public_task(self):
        public=public_tasks([dict(task_id="x",category="market",start_date="2026-01-01",entry_date="2026-01-05",resolve_date="2026-02-01",actual=99,secret="m")])[0]
        self.assertEqual(set(public),{"task_id","category","start_date"})
    def test_hash_and_gate(self):
        for line in (C.EVENTS/"sha256.txt").read_text("utf-8").splitlines():
            h,name=line.split(); p=C.EVENTS/name
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),h)
            s=json.loads(p.read_text("utf-8"));gate=TimeGate(s)
            first=s["events"][0]["docs"][0]
            self.assertIn("BLOCKED",gate._check(first["ann_id"],s["baseline_date"]))
            self.assertEqual(gate._check(first["ann_id"],first["publish_date"])["ann_id"],first["ann_id"])
            for e in s["events"]:
                for f in e["fundamentals_pit"]:self.assertLessEqual(f["announce_date"],e["date"])
    def test_actual_tasks(self):
        all_tasks=[t for c in C.UNIVERSE for t in build_tasks(c)]
        self.assertEqual(sum(t["category"]=="fundamental" for t in all_tasks),72)
        self.assertEqual(sum(t["category"]=="market" for t in all_tasks),54)
        for t in all_tasks:
            if t["category"]=="market" and t["entry_date"]:self.assertGreater(t["entry_date"],t["start_date"])
        results=[v for c in C.UNIVERSE for v in resolve_all_for_stock(c).values()]
        self.assertEqual(len(results),126)
        self.assertTrue(all(v["resolved"] for v in results))
    def test_manifest_hashes(self):
        m=json.loads((C.DATA/"manifest_v2.json").read_text("utf-8"))
        for name,digest in m["data_hashes"].items():
            self.assertEqual(hashlib.sha256((C.DATA/name).read_bytes()).hexdigest(),digest)

if __name__=="__main__": unittest.main()
