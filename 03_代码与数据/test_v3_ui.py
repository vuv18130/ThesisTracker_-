import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import v3_ui_data as ui


class RootAdapterTest(unittest.TestCase):
    def test_china_clock(self):
        self.assertEqual(ui.beijing_clock(datetime(2026,12,25,17,42,0,tzinfo=timezone.utc)), "2026-12-26 01:42:00")
        self.assertEqual(ui.display_time("2026-12-25T17:42:00Z"), "2026-12-26 01:42:00")
        self.assertIsNone(ui.age_seconds("2026-12-25T17:42:00"))

    def test_real_fixture_separation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root/"live").mkdir()
            (root/"live"/"fixture_state.json").write_text(json.dumps({"mode":"fixture","new_tasks":[]}))
            self.assertIsNone(ui.read_live_state(root)[0])
            self.assertEqual(ui.read_live_state(root,fixture=True)[0]["mode"],"fixture")
            (root/"live"/"state.json").write_text("{partial")
            self.assertIsNotNone(ui.read_live_state(root)[1])
            (root/"live"/"state.json").write_text(json.dumps({"mode":"tracking","new_tasks":[]}))
            self.assertEqual(ui.read_live_state(root)[0]["mode"],"tracking")

    def test_paid_model_boundary(self):
        args=("v3a","model",["688256"],1,42,.1)
        plan=ui.experiment_command(*args)
        mock=ui.experiment_command(*args, action="mock")
        paid=ui.experiment_command(*args, action="terminal_online")
        self.assertNotIn("--execute-llm", plan)
        self.assertIn("--mock", mock)
        self.assertIn("--execute-llm", paid)
        self.assertNotIn("--execute-llm",ui.live_command())
        with tempfile.TemporaryDirectory() as tmp, patch("v3_ui_data.subprocess.Popen") as popen:
            log=Path(tmp)/"live"/"tracking.log"
            with self.assertRaises(ValueError): ui.launch_local(paid,log,tmp)
            with self.assertRaises(ValueError): ui.launch_local(ui.live_command()+["--execute-llm"],log,tmp,kind="tracking")
            popen.assert_not_called()
            ui.launch_local(mock,log,tmp)
            popen.assert_called_once()
            ui.launch_local(ui.live_command(),log,tmp,kind="tracking")
            self.assertEqual(popen.call_count,2)

    def test_explicit_paid_live_whitelist(self):
        command = ui.live_model_command(8)
        self.assertEqual(command[-3:], ["--execute-llm", "--max-calls", "8"])
        for bad in (0, 21, True, 2.5, "8"):
            with self.assertRaises(ValueError):
                ui.live_model_command(bad)
        with tempfile.TemporaryDirectory() as tmp, patch("v3_ui_data.subprocess.Popen") as popen, patch("v3_ui_data.model_config_fingerprint",return_value="configured"):
            log=Path(tmp)/"tracking.log"
            with self.assertRaises(ValueError):
                ui.launch_local(command, log, tmp,kind="live_model")  # no approval
            with self.assertRaises(ValueError):
                ui.launch_local(command+["--fixture","fake.json"], log,tmp,kind="live_model",authorized=True)
            with self.assertRaises(ValueError):
                ui.launch_local(command[:-1]+["21"], log,tmp,kind="live_model",authorized=True)
            with patch("v3_ui_data.model_config_fingerprint",return_value=None):
                with self.assertRaises(ValueError):
                    ui.launch_local(command,log,tmp,kind="live_model",authorized=True)
            (Path(tmp)/"live").mkdir()
            (Path(tmp)/"live"/"state.lock").touch()
            with self.assertRaises(ValueError):
                ui.launch_local(command,log,tmp,kind="live_model",authorized=True)
            (Path(tmp)/"live"/"state.lock").unlink()
            popen.assert_not_called()
            ui.launch_local(command,log,tmp,kind="live_model",authorized=True)
            self.assertEqual(popen.call_args.args[0],command)
            popen.assert_called_once()

    def test_evaluation_discovery_and_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); p=root/"evaluation"/"v3-r01"/"evaluation.json"; p.parent.mkdir(parents=True)
            p.write_text('{"runs":[]}')
            self.assertEqual(list(ui.report_catalog(root)), ["v3-r01"])
            s=ui.score_rows({"scores":{"gated":{"n":12,"brier":.2,"acc":.7}},"baseline_scores":{"equal_0_5":{"n":12,"brier":.25}}})
            self.assertEqual([x["类型"] for x in s],["实验臂","确定性基线"])
            self.assertEqual(s[0]["共同任务"],12)


if __name__=="__main__": unittest.main()
