import csv
import os
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime
from unittest.mock import patch
import live_engine as L


class LiveTests(unittest.TestCase):
    CODE="688256"
    NOW=datetime(2026,12,25,23,0,tzinfo=L.BJ)
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name)
        self.source = self.root / "test_archive"
        if os.environ.get("THESISTRACKER_REAL_ARCHIVE") == "1":
            self.source = L.C.ROOT
        else:
            self.write_fixture(self.source)

    def write_fixture(self, root):
        """A temporary, synthetic page and pinned index, never used in production."""
        data = root / "data"
        cache = data / "raw" / "pdf_text"
        cache.mkdir(parents=True)
        aid = "9900000001"
        text = "Synthetic FY2025: revenue growth 11%, profit growth 12%, gross margin 13%."
        digest = L.sha_bytes(b"synthetic test source")
        entry = dict(company_code=self.CODE, publish_date="2026-03-01",
                     pdf_sha256=digest, page_sha256=[L.sha_bytes(text.encode())])
        (data / "evidence_manifest.json").write_text(
            json.dumps({"documents": {aid: entry}}), encoding="utf-8")
        path = cache / (aid + ".json")
        path.write_text(json.dumps(dict(pdf_sha256=digest, pages=[text])), encoding="utf-8")
        with (data / "verified_metrics.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["code", "period", "metric", "ann_id", "page", "verified_value", "pdf_sha256"])
            for metric, value in [("revenue_yoy", 11), ("net_profit_yoy", 12), ("gross_margin", 13)]:
                w.writerow([self.CODE, "20251231", metric, aid, 1, value, digest])
        return path

    def test_missing_or_changed_page_blocks_tasks_then_recovers(self):
        root = self.root / "negative_case"
        path = self.write_fixture(root)
        original = path.read_bytes()
        state = L.new_state()
        for corrupt in (None, b'{"pages":[]}', original.replace(b"11%", b"99%")):
            if corrupt is None:
                path.unlink()
            else:
                path.write_bytes(corrupt)
            self.assertEqual(L.create_tasks(root, state, self.NOW, [self.CODE]), [])
            self.assertEqual({g["metric"] for g in state["baseline_gaps"]}, set(L.METRICS))
        path.write_bytes(original)
        tasks = L.create_tasks(root, state, self.NOW, [self.CODE])
        self.assertEqual({t["threshold"] for t in tasks}, {11, 12, 13})
        self.assertEqual(state["baseline_gaps"], [])

    def task(self,now=None):
        state=L.new_state()
        L.scan_once(self.source,state,[],now or self.NOW,[self.CODE],source_status="test")
        self.assertEqual(len(state["pending_predictions"]),3)
        return state
    def test_next_period_actual_bj(self):
        self.assertEqual(L.next_period(self.NOW),"20261231")
        self.assertEqual(L.next_period(datetime(2027,1,1,tzinfo=L.BJ)),"20270331")
        self.assertEqual(L.next_period(datetime(2026,12,31,tzinfo=L.BJ)),"20270331")
    def test_verified_baseline_no_fake_probability(self):
        state=self.task()
        for t in state["pending_predictions"]:
            self.assertEqual(t["period"],"20261231")
            self.assertEqual(t["baseline"]["period"],"20251231")
            self.assertIsNone(t["prob"])
            self.assertEqual(t["status"],"awaiting_model")
        L.scan_once(self.source,state,[],self.NOW,[self.CODE],source_status="test")
        self.assertEqual(len(state["pending_predictions"]),3)
        self.assertEqual(state["new_tasks"],[])
    def test_mock_model_and_persisted_attempt_dedup(self):
        state=self.task(); seen=[]
        def mock(payload):
            seen.append(payload)
            rows=[{"task_id":t["task_id"],"prob":.61,"reason":"模拟验证","evidence_ids":[payload["evidence"][0]["id"]]} for t in payload["tasks"]]
            return json.dumps({"predictions":rows}),"mock-only"
        budget=[2]
        L.update_predictions(self.source,state,self.NOW,[self.CODE],mock,budget,lambda:None)
        self.assertEqual(len(seen),1);self.assertEqual(budget[0],1)
        self.assertEqual(len(seen[0]["latest_verified_archived_metrics"]),3)
        self.assertTrue(all(t["prob"]==.61 for t in state["pending_predictions"]))
        L.update_predictions(self.source,state,self.NOW,[self.CODE],mock,budget,lambda:None)
        self.assertEqual(len(seen),1)
    def test_invalid_probability_and_unknown_evidence_rejected(self):
        state=self.task();tasks=state["pending_predictions"]
        def bad(payload):
            return json.dumps({"predictions":[{"task_id":t["task_id"],"prob":2,
                 "reason":"invalid","evidence_ids":["unknown"]} for t in payload["tasks"]]}),"mock-only"
        budget=[5];L.update_predictions(self.source,state,self.NOW,[self.CODE],bad,budget,lambda:None)
        self.assertTrue(all(t["prob"] is None for t in tasks))
        self.assertEqual(budget[0],0)
        self.assertEqual(state["runs"][-1]["status"],"failed")
        payload={"predictions":[{"task_id":t["task_id"],"prob":.5,"reason":"ok","evidence_ids":["bad"]} for t in tasks]}
        with self.assertRaises(ValueError): L.strict_predictions(json.dumps(payload),tasks,{"known"})
    def test_future_and_duplicate_observations(self):
        state=L.new_state()
        visible={"ann_id":"9999999999","code":self.CODE,"published_at":"2026-12-25T12:00:00+08:00",
                 "observed_at":"2026-12-25T12:02:00+08:00","is_live":True,"is_formal_report":False}
        future=dict(visible,ann_id="9999999998",published_at="2026-12-26T12:00:00+08:00")
        L.scan_once(self.source,state,[visible,visible,future],self.NOW,[self.CODE],source_status="test")
        self.assertEqual(len(state["observations"]),1)
    def test_close_using_verified_metric_not_fixture_in_live(self):
        state=self.task(); later=datetime(2027,4,1,9,tzinfo=L.BJ)
        obs={"ann_id":"1234567890","code":self.CODE,"report_period":"20261231",
            "is_formal_report":True,"is_live":False,"published_at":"2027-04-01T08:00:00+08:00",
            "observed_at":"2027-04-01T08:10:00+08:00","pdf_sha256":"x"}
        state["observations"]=[obs]
        with patch.object(L,"observed_values",return_value={m:(1000,[2]) for m in L.METRICS}):
            L.settle_tasks(self.source,state,later);self.assertEqual(len(state["settled_predictions"]),0)
            state["observations"][0]["is_live"]=True
            L.settle_tasks(self.source,state,later);self.assertEqual(len(state["settled_predictions"]),3)
            self.assertTrue(all(x["outcome"]==1 for x in state["settled_predictions"]))
            self.assertTrue(all(x["status"]=="resolved_without_prediction" and not x["was_forecast"] for x in state["settled_predictions"]))
    def test_roll_forward_uses_verified_live_formal_pdf(self):
        now=datetime(2028,1,3,9,tzinfo=L.BJ)
        obs={"ann_id":"1234567890","code":self.CODE,"report_period":"20270331",
             "is_formal_report":True,"is_live":False,"published_at":"2027-04-30T08:00:00+08:00",
             "observed_at":"2027-04-30T08:10:00+08:00","pdf_sha256":"x"}
        state=L.new_state();state["observations"]=[obs]
        with patch.object(L,"observed_values",return_value={m:(12.34567,[1,2]) for m in L.METRICS}), patch.object(L,"pdf_pages_from_observation",return_value=["first source page","second source page"]):
            self.assertEqual(L.create_tasks(self.root,state,now,[self.CODE]),[])
            obs["is_live"]=True
            tasks=L.create_tasks(self.root,state,now,[self.CODE])
            self.assertEqual(len(tasks),3)
            self.assertTrue(all(t["threshold"]==12.3457 and t["baseline"]["source_status"]=="live_earliest_observed_formal_pdf_verified" for t in tasks))
            self.assertTrue(all(len(t["baseline_evidence_extra"])==1 for t in tasks))
            self.assertEqual(L.create_tasks(self.root,state,now,[self.CODE]),[])

    def test_model_late_output_rejected(self):
        state=self.task()
        def mock(payload):
            return json.dumps({"predictions":[{"task_id":t["task_id"],"prob":.6,"reason":"mock",
                "evidence_ids":[payload["evidence"][0]["id"]]} for t in payload["tasks"]]}),"mock-only"
        L.update_predictions(self.source,state,self.NOW,[self.CODE],mock,[1],lambda:None,
                             clock=lambda:datetime(2026,12,31,tzinfo=L.BJ))
        self.assertTrue(all(t["prob"] is None for t in state["pending_predictions"]))
        self.assertEqual(state["runs"][-1]["status"],"failed")

    def test_rate_limit_watch_stops_without_retry(self):
        from live_feed import FeedRateLimited
        with patch.object(L.C,"ROOT",self.root), patch("live_feed.poll_feed",side_effect=FeedRateLimited("mock")) as poll:
            L.main(["--watch","--network","--codes",self.CODE])
            s=json.loads((self.root/"live/state.json").read_text(encoding="utf-8"))
            self.assertEqual(s["source_status"],"rate_limited_stopped")
            self.assertEqual(poll.call_count,1)
            self.assertEqual(s["status"],"stopped")
    def test_partial_scan_status(self):
        with patch.object(L.C,"ROOT",self.root), patch("live_feed.poll_feed",return_value=[]), patch("live_feed.read_status",return_value={"state":"partial"}):
            L.main(["--once","--network","--codes",self.CODE])
            s=json.loads((self.root/"live/state.json").read_text(encoding="utf-8"))
            self.assertEqual(s["source_status"],"network_partial")
    def test_stop_flag_command(self):
        with patch.object(L.C,"ROOT",self.root):
            with L.Lock(self.root/"live/state.lock"):
                L.main(["--stop"])
                self.assertTrue((self.root/"live/stop.flag").exists())

    def test_lock_one_instance(self):
        p=self.root/"lock"
        with L.Lock(p):
            with self.assertRaises(SystemExit):
                with L.Lock(p):pass
        self.assertFalse(p.exists())


if __name__=="__main__":unittest.main()
