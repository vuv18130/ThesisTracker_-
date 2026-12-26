"""Read-only UI adapter for the V3 root engine; no model/network imports."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
BEIJING = timezone(timedelta(hours=8), name="CST")
LIVE = ROOT / "live"


def beijing_clock(now=None):
    now = now or datetime.now(timezone.utc)
    return now.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M:%S")


def read_json(path):
    """Do not conflate missing/partial data with a successful empty result."""
    try:
        result = json.loads(Path(path).read_text("utf-8-sig"))
        return (result, None) if isinstance(result, dict) else (None, "状态格式不是 JSON 对象")
    except FileNotFoundError:
        return None, "尚无状态文件"
    except (OSError, ValueError):
        return None, "状态正在写入或无法读取；下次刷新重试"


def read_live_state(root=ROOT, *, fixture=False):
    return read_json(Path(root) / "live" / ("fixture_state.json" if fixture else "state.json"))


def display_time(value):
    if not isinstance(value, str) or not value:
        return "—"
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    return d.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M:%S") if d.tzinfo else value + "（原时区未注明）"


def age_seconds(value, now=None):
    if not isinstance(value, str) or not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if not d.tzinfo:
            return None
        return (now or datetime.now(timezone.utc)).timestamp() - d.timestamp()
    except (ValueError, OverflowError):
        return None


def array(value):
    if isinstance(value, list):
        return value
    return []


def objects(value):
    return [x for x in array(value) if isinstance(x, dict)]


def live_command(watch=True):
    # Public-data tracking explicitly requested; never pass --execute-llm.
    return [sys.executable, "live_engine.py", "--watch" if watch else "--once", "--network"]


def live_model_command(max_calls):
    if type(max_calls) is not int or not 1 <= max_calls <= 20:
        raise ValueError("本次模型调用预算必须为1–20之间的整数。")
    return [sys.executable, "live_engine.py", "--watch", "--network", "--execute-llm", "--max-calls", str(max_calls)]


def model_config_fingerprint(root=ROOT):
    """Server-side readiness/identity; never return/display raw credentials."""
    try:
        from dotenv import dotenv_values
        local = dotenv_values(Path(root) / ".env")
        values = [os.environ.get(key, local.get(key)) for key in ("LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL")]
        if not all(isinstance(v, str) and v.strip() for v in values):
            return None
        return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode("utf-8")).hexdigest()
    except (ImportError, OSError, ValueError):
        return None


def experiment_command(prefix, model, codes, replicates, seed, temperature, anonymize=False,
                       log_requests=False, action="plan"):
    if action not in ("plan", "mock", "terminal_online"):
        raise ValueError("Unknown experiment action")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,63}", prefix or ""):
        raise ValueError("批次前缀须为1–64位字母、数字、下划线或短横线，不以短横线开头。")
    if not model or model.startswith("-") or not codes:
        raise ValueError("请选择至少一家公司并填写合法模型名称。")
    if any(not re.fullmatch(r"\d{6}", code) for code in codes) or len(set(codes)) != len(codes):
        raise ValueError("证券代码需为不重复的六位数字。")
    argv = [sys.executable, "run_experiment.py", "--prefix", prefix, "--model", model, "--codes", *codes,
            "--replicates", str(replicates), "--seed", str(seed), "--temperature", str(temperature)]
    if anonymize:
        argv.append("--anonymize")
    if log_requests:
        argv.append("--log-requests")
    if action == "mock":
        argv.append("--mock")
    if action == "terminal_online":
        argv.append("--execute-llm")   # display only, never execute via dashboard
    return argv


def launch_local(argv, log_path, root=ROOT, *, kind="mock", authorized=False):
    """Paid live mode is an exact separate allowlist and needs explicit confirmation."""
    argv = [str(a) for a in argv]
    if "--execute-llm" in argv and kind != "live_model":
        raise ValueError("研究实验不允许工作台触发付费模型；请在终端执行。")
    if argv[0] != sys.executable:
        raise ValueError("只允许当前 Python 环境。")
    if kind == "tracking":
        if argv not in (live_command(True), live_command(False)):
            raise ValueError("非法公开跟踪命令。")
    elif kind == "live_model":
        if authorized is not True:
            raise ValueError("未明确授权实时付费模型，拒绝启动。")
        if len(argv) != 7 or not re.fullmatch(r"[1-9]|1[0-9]|20", argv[-1]) or argv != live_model_command(int(argv[-1])):
            raise ValueError("实时模型命令不在严格白名单内。")
        if not model_config_fingerprint(root):
            raise ValueError("本机根 .env 或环境中没有完整模型配置。")
        if (Path(root) / "live" / "state.lock").exists():
            raise ValueError("已有跟踪锁，请先优雅停止原进程。")
    elif kind == "mock":
        if len(argv) < 3 or argv[1] != "run_experiment.py" or "--mock" not in argv:
            raise ValueError("只允许无费用模拟实验。")
    else:
        raise ValueError("不支持的工作台进程类型。")
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as log:
        proc = subprocess.Popen(argv, cwd=Path(root), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return proc


def active(proc):
    return proc is not None and proc.poll() is None


def report_catalog(root=ROOT):
    base = Path(root) / "evaluation"
    return {str(p.parent.relative_to(base)): p for p in sorted(base.rglob("evaluation.json"))}


def score_rows(group):
    rows = []
    for source, values in (("实验臂", group.get("scores", {})), ("确定性基线", group.get("baseline_scores", {}))):
        if not isinstance(values, dict):
            continue
        for name, row in values.items():
            if not isinstance(row, dict):
                continue
            rows.append({"类型": source, "方案": name, "共同任务": row.get("n"), "Brier": row.get("brier"),
                         "方向正确率": row.get("acc"), "平均提前天数": row.get("mean_lead_days")})
    return rows


def run_statuses(root=ROOT, limit=60):
    rows = []
    for p in (Path(root) / "runs").glob("*/meta.json"):
        meta, error = read_json(p)
        status, _ = read_json(p.parent / "status.json")
        if not meta:
            continue
        codes = meta.get("codes") or []
        completed = sorted(x.parent.name for x in p.parent.glob("*/result.json"))
        rows.append({"批次": p.parent.name, "臂": meta.get("mode"), "类型": "合成验证" if meta.get("mock") else "模型/派生臂",
                     "完成公司": f"{len(completed)}/{len(codes)}", "状态": "已完成" if status and status.get("complete") else "未完成/无最终状态",
                     "_mtime": p.stat().st_mtime})
    rows.sort(key=lambda x: x.pop("_mtime"), reverse=True)
    return rows[:limit]
