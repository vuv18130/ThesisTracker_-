"""Orchestrate the controlled ThesisTracker V3 experiment.

Default: print a plan, without touching runs, outputs, or a model API.
--mock: run deterministic synthetic smoke test (no key, never experimental evidence).
--execute-llm: explicitly run actual model calls and paired comparisons.

Each replicate runs Static -> Stateless / Full (same initial state) -> Gated / Adaptive
(same stateless proposal), then scores all five arms separately for that replicate.
Existing run/output paths are never reused.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
MODES = ("static", "stateless", "full", "gated", "adaptive")


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    launch = p.add_mutually_exclusive_group()
    launch.add_argument("--mock", action="store_true", help="execute synthetic no-key smoke test")
    launch.add_argument("--execute-llm", action="store_true", help="explicitly execute online LLM experiment")
    p.add_argument("--prefix", help="unique run prefix, letters/digits/_/- only; default is UTC timestamp")
    p.add_argument("--model", default="deepseek-v4-pro-0813")
    p.add_argument("--codes", nargs="+")
    p.add_argument("--seed", type=int, help="replicate 1 seed; increments by one each replicate")
    p.add_argument("--temperature", type=float)
    p.add_argument("--anonymize", action="store_true")
    p.add_argument("--log-requests", action="store_true")
    p.add_argument("--replicates", type=int, default=1, help="independent run names and scores; no cross-replicate significance claimed")
    p.add_argument("--root", type=Path, default=ROOT, help="ThesisTracker code directory")
    return p


def resolve_prefix(args):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return args.prefix or (("mock" if args.mock else "v3") + "-" + stamp)


def command_plan(args, prefix=None):
    """Return a list of round records with argv arrays and all intended output paths."""
    prefix = prefix or resolve_prefix(args)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", prefix):
        raise ValueError("prefix must be 1-64 letters/digits/underscore/dash")
    if not 1 <= args.replicates <= 20:
        raise ValueError("replicates must be 1-20")
    if args.seed is not None and not 0 <= args.seed <= 2**31-args.replicates:
        raise ValueError("seed must be non-negative and all replicate seeds fit a signed 32-bit integer")
    if args.temperature is not None and (not math.isfinite(args.temperature) or not 0 <= args.temperature <= 2):
        raise ValueError("temperature must be finite and within [0, 2]")
    if args.codes is not None and (any(not re.fullmatch(r"\d{6}", c) for c in args.codes) or len(args.codes) != len(set(args.codes))):
        raise ValueError("stock codes must be unique six-digit codes")
    rounds = []
    for i in range(args.replicates):
        rname = f"{prefix}-r{i+1:02d}"
        run_names = {m: f"{rname}-{m}" for m in MODES}
        out = Path("evaluation") / rname
        common = ["--protocol", "controlled", "--model", args.model]
        if args.codes:
            common += ["--codes", *args.codes]
        if args.seed is not None:
            common += ["--seed", str(args.seed + i)]
        if args.temperature is not None:
            common += ["--temperature", str(args.temperature)]
        if args.anonymize:
            common.append("--anonymize")
        if args.log_requests:
            common.append("--log-requests")
        if args.mock:
            common.append("--mock")
        commands = []
        for mode in MODES:
            command = [sys.executable, "agent.py", "--mode", mode, "--run-name", run_names[mode], *common]
            if mode in ("stateless", "full"):
                command += ["--init-run", run_names["static"]]
            elif mode in ("gated", "adaptive"):
                command += ["--proposal-run", run_names["stateless"]]
            commands.append(command)
        commands.append([sys.executable, "replay.py", *run_names.values(), "--out", str(out)] + (["--no-quote-check"] if args.mock else []))
        rounds.append({"round": i+1, "name": rname, "runs": [str(Path("runs") / rn) for rn in run_names.values()],
                       "output": str(out), "commands": commands})
    return rounds


def preflight(root: Path, rounds):
    """Check the complete batch before launching even the first arm."""
    for file in ("agent.py", "replay.py"):
        if not (root / file).is_file():
            raise ValueError(f"missing expected entry point: {root / file}")
    conflicts = [str(root / p) for r in rounds for p in [*r["runs"], r["output"]] if (root / p).exists() or (root / p).is_symlink()]
    if conflicts:
        raise FileExistsError("Refusing to reuse existing paths. Choose a new --prefix:\n" + "\n".join(conflicts))


def display(rounds, args):
    mode = "synthetic smoke test" if args.mock else "actual calls authorized" if args.execute_llm else "plan only (NO model calls)"
    print(f"Mode: {mode}")
    print(f"Workspace: {args.root.resolve()}")
    for r in rounds:
        print(f"\nReplicate {r['round']}: {r['name']}")
        for argv in r["commands"]:
            print(shlex.join(argv))
    print("\nReplicates are separate cohorts; outputs do not assert statistical significance.")
    if not (args.mock or args.execute_llm):
        print("To execute, repeat the command with --mock for a smoke test or --execute-llm for online calls, and a fresh prefix.")


def execute(root, rounds, prefix):
    # Prevent another instance of *this* runner from colliding on the same prefix.
    lock = root / "evaluation" / f".{prefix}.launch-lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("x", encoding="utf-8") as f:
        f.write("active\n")
    try:
        preflight(root, rounds)
        for r in rounds:
            for command in r["commands"]:
                subprocess.run(command, cwd=root, check=True)
            report = root / r["output"] / "evaluation.json"
            # Prevent quietly treating a runner that failed to emit a score as successful.
            if not report.is_file():
                raise RuntimeError(f"Replay returned normally but did not create {report}")
            try:
                result = json.loads(report.read_text(encoding="utf-8"))
            except (ValueError, OSError) as exc:
                raise RuntimeError(f"Unreadable replay output: {report}") from exc
            scored = result.get("runs") if isinstance(result, dict) else None
            expected = {Path(name).name for name in r["runs"]}
            if (not isinstance(scored, list) or not all(isinstance(item, dict) for item in scored)
                    or len(scored) != len(expected)
                    or {item.get("run_name") for item in scored} != expected):
                raise RuntimeError(f"Missing or mismatched run scores: {report}")
    finally:
        lock.unlink(missing_ok=True)


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    args.root = args.root.resolve()
    try:
        prefix = resolve_prefix(args)
        rounds = command_plan(args, prefix)
        display(rounds, args)
        if not (args.mock or args.execute_llm):
            return 0
        preflight(args.root, rounds)
        execute(args.root, rounds, prefix)
        print("\nAll rounds completed:", ", ".join(r["output"] for r in rounds))
        return 0
    except subprocess.CalledProcessError as exc:
        print(f"Stopped after failing command (exit {exc.returncode}); inspect partial runs and choose a new prefix.", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
