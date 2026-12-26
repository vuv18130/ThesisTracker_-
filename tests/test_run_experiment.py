from pathlib import Path
import contextlib
import io
import json
import tempfile
import unittest
from unittest.mock import patch
import subprocess
from run_experiment import parser, command_plan, main, preflight, execute


def val(argv, key):
    i = argv.index(key)
    return argv[i+1]


class PlanTests(unittest.TestCase):
    def test_controlled_dependencies(self):
        args = parser().parse_args(["--prefix","unit","--codes","688256","688981",
                                    "--model","example","--seed","123","--temperature","0.1",
                                    "--anonymize","--log-requests","--replicates","2"])
        rounds = command_plan(args)
        self.assertEqual(len(rounds), 2)
        for i, r in enumerate(rounds):
            c = r["commands"]
            self.assertEqual([val(x, "--mode") for x in c[:5]], ["static","stateless","full","gated","adaptive"])
            self.assertEqual(val(c[1],"--init-run"), val(c[0],"--run-name"))
            self.assertEqual(val(c[2],"--init-run"), val(c[0],"--run-name"))
            self.assertEqual(val(c[3],"--proposal-run"), val(c[1],"--run-name"))
            self.assertEqual(val(c[4],"--proposal-run"), val(c[1],"--run-name"))
            for x in c[:5]:
                self.assertEqual(val(x,"--model"),"example")
                self.assertEqual(val(x,"--seed"),str(123+i))
                self.assertEqual(val(x,"--temperature"),"0.1")
                self.assertEqual(x[x.index("--codes")+1:x.index("--codes")+3],["688256","688981"])
                self.assertIn("--anonymize",x)
                self.assertIn("--log-requests",x)
            self.assertEqual(c[-1][2:7],[val(x,"--run-name") for x in c[:5]])
            self.assertEqual(val(c[-1],"--out"),str(Path("evaluation") / f"unit-r{i+1:02d}"))
        self.assertNotEqual(rounds[0]["runs"],rounds[1]["runs"])

    def test_mock_option_and_dry_mode(self):
        args=parser().parse_args(["--mock","--prefix","safe"])
        self.assertTrue(all("--mock" in c for c in command_plan(args)[0]["commands"][:5]))
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            with patch("run_experiment.subprocess.run") as proc:
                self.assertEqual(main(["--prefix","dry","--root",temp]),0)
                proc.assert_not_called()
                self.assertEqual(list(Path(temp).iterdir()),[])

    def test_conflict_fails_whole_batch_before_run(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            root=Path(temp); (root/"agent.py").touch(); (root/"replay.py").touch()
            (root/"runs"/"repeat-r02-full").mkdir(parents=True)
            with patch("run_experiment.subprocess.run") as proc:
                self.assertEqual(main(["--mock","--prefix","repeat","--root",temp,"--replicates","2"]),1)
                proc.assert_not_called()

    def test_stops_on_failed_command(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            root=Path(temp); (root/"agent.py").touch(); (root/"replay.py").touch()
            with patch("run_experiment.subprocess.run",side_effect=subprocess.CalledProcessError(1,["fail"])) as proc:
                self.assertEqual(main(["--mock","--prefix","safe","--root",temp]),1)
                self.assertEqual(proc.call_count,1)
                self.assertFalse((root/"evaluation"/".safe.launch-lock").exists())

    def test_invalid_options(self):
        for flags in (["--prefix","../evil"],["--replicates","0"],["--seed","-1"],
                      ["--temperature","nan"],["--codes","1"],["--codes","688256","688256"]):
            with self.assertRaises(ValueError):
                command_plan(parser().parse_args(flags))

    def test_simulated_complete_outputs(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            root=Path(temp); (root/"agent.py").touch(); (root/"replay.py").touch()
            def command(args,cwd,check):
                if "replay.py" in args:
                    out=root/val(args,"--out");out.mkdir(parents=True)
                    (out/"evaluation.json").write_text(json.dumps({"runs":[{"run_name":n} for n in args[2:7]]}))
            with patch("run_experiment.subprocess.run",side_effect=command) as proc:
                self.assertEqual(main(["--mock","--prefix","verified","--root",temp,"--replicates","2"]),0)
                self.assertEqual(proc.call_count,12)
