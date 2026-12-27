import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from build_offline_demo import cohort, is_day, is_prob, legacy_label, make_html, payload_text


def fixture_result(tmp: Path, run="pro-full"):
    p = tmp / run / "123456" / "result.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({
        "code": "123456", "name": "</script><script>bad()</script>", "model": "tester", "mode": "full",
        "tasks": [{"task_id": "T", "claim": "Test", "category": "fundamental"}],
        "history": [{"task_id": "T", "as_of": "2026-01-01", "prob": .8, "reason": "sample", "evidence": ["e"]}],
        "cited_evidence": {"e": {"publish_date":"2025-12-20","text":"example <h2>raw</h2>"}},
    }, ensure_ascii=False), encoding="utf-8")
    return p


class OfflineDemoTest(unittest.TestCase):
    def test_script_payload_round_trip(self):
        data = {"x": "</script><script>alert(1)</script> & 中文"}
        encoded = payload_text(data)
        self.assertNotIn("<", encoded)
        self.assertNotIn(">", encoded)
        self.assertNotIn("&", encoded)
        self.assertEqual(json.loads(encoded), data)

    def test_v2_requires_explicit_labels_no_legacy_inference(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            fixture_result(p)
            d = cohort(p)
            self.assertFalse(d["legacy"])
            t = d["stocks"]["123456"]["tasks"]["T"]
            self.assertEqual(t["label"], {"resolved": False})
            self.assertIsNone(d["stocks"]["123456"]["evidence"]["pro-full"]["e"]["source_status"])
            labeled = cohort(p, labels={"T":{"resolved":True,"resolve_date":"2026-07-30","actual":34.1,"outcome":1}})
            self.assertTrue(labeled["stocks"]["123456"]["tasks"]["T"]["label"]["resolved"])

    def test_bad_history_fails_closed(self):
        self.assertFalse(is_prob(float("nan")))
        self.assertFalse(is_prob(True))
        self.assertFalse(is_day("2026-02-30"))
        with tempfile.TemporaryDirectory() as tmp:
            p=fixture_result(Path(tmp))
            d=json.loads(p.read_text(encoding="utf-8"))
            d["history"][0]["prob"] = 3
            p.write_text(json.dumps(d), encoding="utf-8")
            with self.assertRaises(ValueError):
                cohort(Path(tmp))

    def test_replay_template_no_dependency_or_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            fixture_result(p)
            page = make_html([cohort(p)])
            self.assertIn("connect-src 'none'", page)
            self.assertNotIn("<script src=", page)
            self.assertNotIn("http://",page.replace("http://www.w3.org/2000/svg",""))
            self.assertNotIn("https://",page)
            self.assertNotIn("</script><script>bad()",page)
            self.assertNotIn("innerHTML",page)

    def test_legacy_label_valid_steps(self):
        x=legacy_label({"metric":"gross_margin","period":"20260930","threshold":24,"op":">","resolve_date":"2026-11-13"}, "688981", Path("."),{("688981","20260930"):{"gross_margin":"25.5895"}})
        self.assertEqual(x,{"actual":25.5895,"outcome":1,"resolved":True,"resolve_date":"2026-11-13"})

    @unittest.skipUnless(shutil.which("node"), "Node optional (front-end smoke test)")
    def test_js_parsing_and_interaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            fixture_result(p)
            data=cohort(p, labels={"T":{"resolved":True,"resolve_date":"2026-07-30","actual":34.1,"outcome":1}})
            generated=make_html([data])
            # The DOM runner reads stdin as UTF-8, including on Windows.
            result = subprocess.run(
                ["node", str(Path(__file__).parent / "test_demo_dom.cjs")],
                input=generated.encode("utf-8"), capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))


if __name__ == "__main__":
    unittest.main()
