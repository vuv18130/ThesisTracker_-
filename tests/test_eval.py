"""Offline unit tests: no API key, no network, no model invocation."""
from __future__ import annotations
import unittest
import tempfile
from pathlib import Path
from score import *

T={"task_id":"A-F-Q-GM","category":"fundamental","metric":"gross_margin","op":">","threshold":20,
   "resolve_date":"2026-04-01","period":"Q"}
M={"task_id":"A-M-E","category":"market","metric":"excess_ret_20d","op":">","threshold":0,
   "start_date":"2026-01-03","resolve_date":"2026-02-03"}
R=lambda t,y=1:{"task_id":t["task_id"],"resolve_date":t["resolve_date"],"outcome":y,"resolved":True}
H=lambda t,p,d,**kw:{"task_id":t["task_id"],"prob":p,"as_of":d,**kw}

class TestScore(unittest.TestCase):
    def test_forecast_window_and_invalid(self):
        t=T;r=R(t)
        h=[H(t,.2,'2026-01-01'),H(t,.4,'2026-03-02'),H(t,.5,'2026-03-03',status="fallback"),
           H(t,.99,'2026-04-01'),H(t,.8,'2026-04-03'),H(t,.3,'2026-01-01'),H(t,float("nan"),'2026-02-03')]
        by,counts=histories({"history":h},{t["task_id"]:t},{t["task_id"]:r})
        self.assertEqual(len(by[t["task_id"]]),2)
        self.assertEqual(counts,{"invalid_or_fallback":2,"out_of_window":2,"duplicate_task_date":1})
        self.assertEqual(choose(by[t["task_id"]],t,r,"issued")["prob"],.2)
        self.assertEqual(choose(by[t["task_id"]],t,r,"final")["prob"],.4)
        self.assertEqual(choose(by[t["task_id"]],t,r,"lead60")["prob"],.2)
        self.assertIsNone(choose(by[t["task_id"]],t,r,"lead100"))
    def test_market_issue_only_prevents_partial_path(self):
        t=M;r=R(t);h=[H(t,.3,'2026-01-03'),H(t,.7,'2026-01-05')]
        by,counts=histories({"history":h},{t["task_id"]:t},{t["task_id"]:r},market_issue_only=True)
        self.assertEqual(len(by[t["task_id"]]),1);self.assertEqual(counts["out_of_window"],1)
        by,_=histories({"history":h},{t["task_id"]:t},{t["task_id"]:r})
        self.assertEqual(choose(by[t["task_id"]],t,r,"issued")["prob"],.3)
        self.assertEqual(choose(by[t["task_id"]],t,r,"final")["prob"],.7)
    def test_direction_denominator_and_brier_gain(self):
        t=T;tid=t["task_id"]
        by={tid:[H(t,.2,"2026-01-01"),H(t,.21,"2026-01-02"),H(t,.21,"2026-01-03"),H(t,.3,"2026-01-04"),H(t,.25,"2026-01-05")]}
        d,rr=movement(by,{tid:R(t)},{tid:t});a=d["all"]
        self.assertEqual(a["n_updates"],4);self.assertEqual(a["n_nonzero_updates"],3)
        self.assertAlmostEqual(a["update_dir_acc"],2/3);self.assertAlmostEqual(a["update_coverage"],.75)
        self.assertAlmostEqual(a["sum_brier_gain_all_updates"],.8**2-.75**2)
    def test_market_rolling_baseline_rejects_future_label(self):
        t=M;a={**t,"task_id":"A-M-X"};b={**t,"task_id":"A-M-Y"};c={**t,"task_id":"B-M-Z"}
        tasks={x["task_id"]:x for x in [t,a,b,c]}
        out={t["task_id"]:R(t), a["task_id"]:{**R(a),"resolve_date":"2026-01-02"},
             b["task_id"]:{**R(b,0),"resolve_date":"2026-01-03"}, c["task_id"]:{**R(c,0),"resolve_date":"2026-01-02"}}
        self.assertAlmostEqual(simple_baseline(t,"2026-01-03",tasks,out,{}),2/3)
    def test_fund_baseline_uses_only_visible_metrics(self):
        stream={"baseline_date":"2026-01-01","baseline_fundamentals":[{"period":"2025Q3","announce_date":"2025-10-01","gross_margin_pct":10}],
                "events":[{"date":"2026-02-01","fundamentals_pit":[{"period":"2025Q4","announce_date":"2026-02-01","gross_margin_pct":30}]}]}
        self.assertEqual(simple_baseline(T,"2026-01-15",{}, {},stream),.35)
        self.assertEqual(simple_baseline(T,"2026-02-01",{}, {},stream),.65)
    def test_evidence_absent_not_failure_and_future_reference(self):
        d={"history":[{"as_of":"2026-02-03","evidence":["x","y","z"]}],
           "cited_evidence":{"x":{"ann_id":"ABC","page":1,"text":"abc","publish_date":"2026-02-01"},
                             "y":{"ann_id":"DEF","page":2,"text":"def","publish_date":"2026-02-04"}}}
        with tempfile.TemporaryDirectory() as root:
            r=evidence_check(d,root)
            self.assertEqual(r["not_checked"],2);self.assertEqual(r["mismatch"],0)
            self.assertEqual(r["future_reference"],1);self.assertEqual(r["missing_id"],1)
            self.assertEqual(r["checked"],0)
    def test_cluster_paired_and_single_company(self):
        row={"task_id":"A-X","code":"A","outcome":1,"brier_loss":.3}
        a=[row];b=[{**row,"brier_loss":.2}]
        self.assertAlmostEqual(paired_robustness(a,b)["difference"],-.1)
        self.assertIsNone(paired_robustness(a,b)["bootstrap95"])
        with self.assertRaises(ValueError):paired_robustness(a,[{**row,"task_id":"B-Y"}])
    def test_metric_empty_and_half(self):
        self.assertIsNone(metric([])["brier"])
        self.assertEqual(metric([{"prob":.5,"outcome":1},{"prob":.5,"outcome":0}])["brier"],.25)

class TestLegacyReplay(unittest.TestCase):
    def test_legacy_archive_reproduces_actual(self):
        from evaluate import evaluate_suite,DEFAULT_ROOT
        root=DEFAULT_ROOT/"legacy_v1"
        if not root.exists():root=DEFAULT_ROOT/"legacy_snapshot"
        if not (root/"runs/pro-static/meta.json").exists():
            # Reassemble the same V1 layout from the team's distributed snapshot.
            # Fail on missing input rather than dropping the regression test.
            from shutil import copytree, copyfile
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            root = Path(tmp.name)
            data = DEFAULT_ROOT / "03_代码与数据" / "data"
            for arm in ("pro-static", "pro-stateless", "pro-full"):
                copytree(DEFAULT_ROOT / "02_实验结果与图表" / "runs" / arm,
                         root / "runs" / arm)
            copytree(data / "legacy" / "events", root / "data" / "events")
            copyfile(data / "legacy" / "fundamentals.csv", root / "data" / "fundamentals.csv")
            copytree(data / "raw" / "prices", root / "data" / "raw" / "prices")
        report,_,_,outcomes=evaluate_suite(["pro-static","pro-stateless","pro-full"],root,True,False)
        self.assertEqual(len(outcomes),126)
        self.assertEqual([x["final"]["n"] for x in report["runs"]],[80,126,126])
        self.assertEqual([round(x["fund"]["brier"],4) for x in report["runs"]],[.2690,.0996,.1258])
        self.assertEqual([x["flips"] for x in report["runs"]],[0,75,28])
        self.assertEqual([x["movement"]["all"]["archived_n_nonzero"] for x in report["runs"]],[0,248,168])
        self.assertEqual([x["evidence"]["future_reference"] for x in report["runs"]],[0,0,0])
        m=next(g for g in report["common_comparisons"] if g["horizon"]=="lead30" and g["category"]=="fundamental")
        self.assertEqual(m["n_common"],72)
        self.assertAlmostEqual(m["scores"]["pro-full"]["brier"],.1388222222222222)

class TestEvidenceScope(unittest.TestCase):
    def test_only_bundled_legacy_uses_shared_manifest(self):
        import sys
        import types
        from unittest.mock import patch
        import evaluate
        dummy=types.SimpleNamespace(verify_evidence_detail=lambda ev: {"status":"verified","method":"normalized_page_match"})
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);(root/"data").mkdir();(root/"data"/"evidence_manifest.json").write_text("{}")
            with patch.object(evaluate,"DEFAULT_ROOT",root), patch.dict(sys.modules,{"pdf_store":dummy}):
                self.assertIs(evaluate.evidence_verifier_for(root/"legacy_v1",True,True),dummy.verify_evidence_detail)
                self.assertIsNone(evaluate.evidence_verifier_for(root/"external",True,True))
                self.assertIsNone(evaluate.evidence_verifier_for(root/"legacy_v1",True,False))
            (root/"data"/"evidence_manifest.json").unlink()
            with patch.object(evaluate,"DEFAULT_ROOT",root), patch.dict(sys.modules,{"pdf_store":dummy}):
                self.assertIsNone(evaluate.evidence_verifier_for(root/"legacy_v1",True,True))

class TestV2Baseline(unittest.TestCase):
    def test_verified_only_no_future_and_no_vendor_fallback(self):
        from baseline_eval import latest_verified_fundamental
        rows=[
            {"code":"A","period":"2025Q3","announce_date":"2025-11-01","first_report_ann_id":"old","gross_margin_verified":"18"},
            {"code":"A","period":"2025Q4","announce_date":"2026-02-01","first_report_ann_id":"new","gross_margin_verified":"","gross_margin":"90"},
            {"code":"A","period":"2026Q1","announce_date":"2026-04-01","first_report_ann_id":"future","gross_margin_verified":"95"}]
        p,source=latest_verified_fundamental(T,"2026-03-01",rows)
        self.assertEqual(p,.35);self.assertEqual(source["source_ann_id"],"old")
        p,source=latest_verified_fundamental(T,"2025-01-01",rows)
        self.assertEqual(p,.5);self.assertFalse(source["feature_available"])
    def test_matched_cutoff_excludes_resolution_day(self):
        from baseline_eval import choose_cutoff
        stream={"baseline_date":"2026-01-01","events":[{"date":"2026-03-01"},{"date":"2026-03-05"},{"date":"2026-04-01"}]}
        self.assertEqual(choose_cutoff(T,R(T),stream,"lead30"),("2026-03-02","2026-03-01"))
        self.assertEqual(choose_cutoff(T,R(T),stream,"last_pre_resolution_event"),("2026-03-31","2026-03-05"))
        self.assertIsNone(choose_cutoff(M,R(M),stream,"lead30"))
    def test_verification_tier_is_not_model_claim(self):
        from baseline_eval import tier
        self.assertEqual(tier(T,{**R(T),"label_source":"first_report_pdf_verified"}),"fundamental_verified_label_unverified_anchor")
        self.assertEqual(tier({**T,"threshold_source":"first_report_pdf_verified"},{**R(T),"label_source":"first_report_pdf_verified"}),"fundamental_verified_label_and_anchor")
        self.assertEqual(tier(T,{"resolved":False}),"unresolved")

if __name__=="__main__":unittest.main()
