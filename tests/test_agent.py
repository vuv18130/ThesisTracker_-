"""Local regression suite: no API key, no network, no live model outputs."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import agent as A
import config as C
import llm
from memory_policy import blend, gate_for_task, linear_blend, adaptive_for_task


class RecordingModel:
    model = "mock-recording"
    def __init__(self, outputs=None):
        self.payloads = []
        self.outputs = iter(outputs) if outputs is not None else None
    def chat(self, messages, **kwargs):
        x = json.loads(messages[-1]["content"])
        self.payloads.append(x)
        if self.outputs is not None:
            return next(self.outputs)
        return json.dumps({"predictions": [
            {"task_id": t["task_id"], "prob": .70, "reason": "依据指标", "evidence": [x["evidence"][0]["id"]]}
            for t in x["active_tasks"]], "tools": []}, ensure_ascii=False)


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.doc = {"ann_id": "3412345", "title": "中芯国际2026年一季报", "publish_date": "2026-04-30", "category": "一季报"}
        self.stream = {"code": "688981", "name": "中芯国际", "segment": "晶圆制造", "benchmark_name": "科创50",
                       "baseline_docs": [self.doc], "events": [{"event_id": "688981-E01", "docs": [self.doc]}]}
        self.tasks = [{"task_id": "688981-F-20260930-GM", "category": "fundamental", "metric": "gross_margin",
                       "period": "20260930", "op": ">", "threshold": 24, "resolve_date": "2026-11-13",
                       "entry_date": "2099-12-01", "outcome": 1, "claim": "中芯国际2026Q3毛利率高于24%"}]
        self.evidence = {"id": "688981-A3412345-p1-0-50", "ann_id": "3412345", "title": self.doc["title"],
                         "publish_date": self.doc["publish_date"], "page": 1,
                         "text": "中芯国际(SMIC) 688981.SH 毛利率24.6%。https://cninfo.example/3412345.PDF"}
        self.vault = A.IdentifierVault(self.stream, self.tasks, enabled=True)

    def test_json_is_strict(self):
        self.assertEqual(llm.parse_json('```json\n{"ok":true}\n```'), {"ok": True})
        for x in ('[{}]', 'foo {"ok":true}', '{"same":1,"same":2}', '{"bad":NaN}', '{"bad":Infinity}'):
            with self.subTest(x=x), self.assertRaises(ValueError):
                llm.parse_json(x)

    def test_anonymous_roundtrip_and_no_actual_deadline(self):
        m = RecordingModel()
        rows, got = A.run_step(m, None, "stateless", self.stream, "2026-04-30", "688981-E01", [], {},
                               self.tasks, {}, [self.evidence], self.vault, "controlled", 0)
        self.assertEqual(rows[0]["task_id"], self.tasks[0]["task_id"])
        self.assertEqual(rows[0]["evidence"], [self.evidence["id"]])
        self.assertIn(self.evidence["id"], got)
        payload = json.dumps(m.payloads, ensure_ascii=False)
        for field in ("688981", "中芯国际", "SMIC", "3412345", "https://", "resolve_date", "2026-11-13", "2099-12-01", "outcome"):
            self.assertNotIn(field, payload)
        self.assertFalse(self.vault.restore("task", self.tasks[0]["task_id"]))

    def test_no_ablation_difference_except_prior(self):
        m1, m2 = RecordingModel(), RecordingModel()
        tid, eid = self.tasks[0]["task_id"], self.evidence["id"]
        args = (self.stream, "2026-04-30", "688981-E01", [], {}, self.tasks)
        A.run_step(m1, None, "stateless", *args, {}, [self.evidence], self.vault, "controlled", 0)
        A.run_step(m2, None, "full", *args, {tid: {"prob": .2, "as_of": "2026-01-01", "reason": "历史判断",
                      "evidence": [eid]}}, [self.evidence], self.vault, "controlled", 0)
        self.assertIn("prior_thesis", m2.payloads[0])
        self.assertEqual(m1.payloads[0], {k: v for k, v in m2.payloads[0].items() if k != "prior_thesis"})

    def test_invalid_missing_invented_rows_fail_after_retry(self):
        m = RecordingModel(['{"predictions":[]}', '{"predictions":[]}', '{"predictions":[]}'])
        with self.assertRaisesRegex(ValueError, "after 3 responses"):
            A.run_step(m, None, "stateless", self.stream, "2026-04-30", "688981-E01", [], {},
                       self.tasks, {}, [self.evidence], self.vault, "controlled", 0)
        self.assertEqual(len(m.payloads), 3)
        task, ev = self.tasks[0]["task_id"], self.evidence["id"]
        row = {"task_id": self.vault.alias("task", task), "prob": .52,
               "evidence": [self.vault.alias("evidence", ev)], "reason": "可解释"}
        for badrow in (dict(row, prob=True), dict(row, prob=1.1), dict(row, evidence=[ev]),
                       dict(row, task_id=task), dict(row, reason=""), dict(row, evidence=["Vfake"])):
            with self.subTest(badrow=badrow):
                self.assertTrue(A.validate({"predictions": [badrow]}, self.tasks, {ev}, self.vault)[1])
        self.assertTrue(A.validate({"predictions": [row, row]}, self.tasks, {ev}, self.vault)[1])

    def test_bad_tool_parameters_never_dispatch(self):
        reqs = [{"op": "page", "ann_id": self.vault.alias("ann", "3412345"), "page": x}
                for x in [True, "4", [], -2]]
        hits, errors = A._tool_boundary(None, self.vault, reqs, {"3412345": self.doc}, "2026-04-30")
        self.assertEqual(hits, [])
        self.assertEqual(len(errors), 4)

    def test_gate_materiality_and_text_fallback(self):
        old = [{"announce_date": "2025-10-30", "period": "20250930", "gross_margin_pct": 20.0, "value_source": "first_report_pdf_verified_fields"}]
        new = old + [{"announce_date": "2026-04-30", "period": "20260331", "gross_margin_pct": 23.0, "value_source": "first_report_pdf_verified_fields"}]
        self.assertEqual(gate_for_task(self.tasks[0], old, new, "2026-01-01", "2026-04-30", [self.doc])["decision"],
                         "release_material_new_report")
        self.assertEqual(gate_for_task(self.tasks[0], [], [], "2026-01-01", "2026-04-30", [self.doc], [self.evidence])["decision"],
                         "release_quantitative_report_proxy")
        mild = old + [dict(new[-1], gross_margin_pct=20.5)]
        self.assertEqual(gate_for_task(self.tasks[0], old, mild, "2026-01-01", "2026-04-30", [self.doc])["blind_weight"], .60)
        p = blend(.2, .8, .6)
        self.assertTrue(.2 < p < .8)
        self.assertEqual(blend(.2, .8, 1.0), .8)

    def test_end_to_end_mock_static_memory_and_gate(self):
        with TemporaryDirectory() as d, patch.object(C, "RUNS", Path(d)):
            flags = ["--codes", "688981", "--mock", "--anonymize"]
            for mode, opts in [
                ("static", []), ("stateless", ["--init-run", "t-static"]),
                ("full", ["--init-run", "t-static"]), ("gated", ["--proposal-run", "t-stateless"]),
                ("adaptive", ["--proposal-run", "t-stateless"]),
            ]:
                self.assertEqual(A.main(flags + ["--mode", mode, "--run-name", "t-" + mode] + opts), 0)
            got = {m: A.read_json(Path(d) / ("t-" + m) / "688981" / "result.json") for m in A.MODES}
            expected = [r["prob"] for r in got["static"]["history"] if r["is_init"]]
            for arm in ("stateless", "full", "gated", "adaptive"):
                self.assertTrue(got[arm]["shared_init"])
                self.assertEqual([r["prob"] for r in got[arm]["history"] if r["is_init"]], expected)
            self.assertEqual(got["gated"]["execution_kind"], "synthetic_mock")
            self.assertEqual(got["gated"]["usage"].get("calls", 0), 0)
            raw = [r["raw_prob"] for r in got["gated"]["history"]]
            self.assertEqual(raw, [r["prob"] for r in got["stateless"]["history"]])
            self.assertTrue(any(x["gate"]["blind_weight"] < 1 for x in got["gated"]["history"]))
            self.assertEqual(got["adaptive"]["execution_kind"], "synthetic_mock")
            self.assertEqual(got["adaptive"]["usage"].get("calls", 0), 0)
            self.assertEqual([r["raw_prob"] for r in got["adaptive"]["history"]], raw)
            for r in got["adaptive"]["history"]:
                self.assertIn(r["gate"]["blind_weight"], (.6, .8, 1.0))
                if r["prev_prob"] is not None:
                    self.assertEqual(r["prob"], linear_blend(r["prev_prob"], r["raw_prob"], r["gate"]["blind_weight"]))
            self.assertEqual(got["adaptive"]["source_proposals_fingerprint"], got["gated"]["source_proposals_fingerprint"])
            self.assertTrue(all(x["status"] == "valid" for arm in got.values() for x in arm["history"]))
            with self.assertRaisesRegex(ValueError, "configuration/input changed"):
                A.main(flags + ["--mode", "static", "--run-name", "t-static", "--temperature", "0.7"])

    def test_event_linear_policy(self):
        t = self.tasks[0]
        hard = adaptive_for_task(t, "2026-01-01", "2026-04-30", [self.doc])
        self.assertEqual(hard["blind_weight"], .8)
        soft = adaptive_for_task(t, "2026-01-01", "2026-04-30", [dict(self.doc, category="业绩预告")])
        self.assertEqual(soft["blind_weight"], .6)
        future = adaptive_for_task(t, "2026-01-01", "2026-04-30", [dict(self.doc, publish_date="2026-05-01")])
        self.assertEqual(future["blind_weight"], .6)
        self.assertAlmostEqual(linear_blend(.2, .8, .8), .68)
        self.assertAlmostEqual(linear_blend(.2, .8, .6), .56)
        self.assertEqual(adaptive_for_task(dict(t, category="market"), "2026-01-01", "2026-04-30", [self.doc])["blind_weight"], 1.0)

    def test_truncated_completed_result_refused(self):
        with TemporaryDirectory() as d, patch.object(C, "RUNS", Path(d)):
            flags = ["--codes", "688981", "--mock", "--mode", "static", "--run-name", "truncated"]
            self.assertEqual(A.main(flags), 0)
            path = Path(d) / "truncated/688981/result.json"
            result = A.read_json(path)
            result["history"].pop()
            A.atomic_write(path, result)
            self.assertEqual(A.main(flags), 1)

    def test_checkpoint_resumes_after_injected_failure(self):
        with TemporaryDirectory() as d, patch.object(C, "RUNS", Path(d)):
            flags = ["--codes", "688981", "--mock"]
            self.assertEqual(A.main(flags+["--mode", "static", "--run-name", "t-static"]), 0)
            dynamic = flags+["--mode", "stateless", "--run-name", "t-stateless", "--init-run", "t-static"]
            real_step, counter = A.run_step, [0]
            def fail_once(*args, **kwargs):
                counter[0] += 1
                if counter[0] == 2:
                    raise ValueError("intentional smoke failure")
                return real_step(*args, **kwargs)
            stock = Path(d) / "t-stateless" / "688981"
            with patch.object(A, "run_step", fail_once):
                self.assertEqual(A.main(dynamic), 1)
            self.assertFalse((stock / "result.json").exists())
            self.assertTrue((stock / "failure.json").exists())
            cp = A.read_json(stock / "checkpoint.json")
            self.assertEqual(cp["next_step"], 2)
            keys = [(h["task_id"], h["as_of"]) for h in cp["history"]]
            self.assertEqual(A.main(dynamic), 0)
            out = A.read_json(stock / "result.json")
            self.assertFalse((stock / "checkpoint.json").exists())
            self.assertFalse((stock / "failure.json").exists())
            self.assertEqual([(h["task_id"], h["as_of"]) for h in out["history"][:len(keys)]], keys)


if __name__ == "__main__":
    unittest.main()
