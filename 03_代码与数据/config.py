"""Project-wide configuration: stock universe, backtest window, paths."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RAW = DATA / "raw"          # cached API responses (csv/json)
PDF = ROOT.parent / "data" / "pdf"  # shared source documents; versioned metadata stays local          # announcement PDFs
EVENTS = DATA / "events"    # frozen event streams
RUNS = ROOT / "runs"

for _p in (RAW, PDF, EVENTS, RUNS):
    _p.mkdir(parents=True, exist_ok=True)


def event_dir(legacy=False):
    return DATA / 'legacy/events' if legacy else EVENTS

# A-share hard-tech universe covering the AI value chain.
UNIVERSE = {
    "688256": {"name": "寒武纪", "segment": "AI算力芯片", "board": "科创板"},
    "688041": {"name": "海光信息", "segment": "AI算力芯片", "board": "科创板"},
    "688981": {"name": "中芯国际", "segment": "晶圆制造", "board": "科创板"},
    "002371": {"name": "北方华创", "segment": "半导体设备", "board": "深主板"},
    "688008": {"name": "澜起科技", "segment": "存储/互连芯片", "board": "科创板"},
    "300308": {"name": "中际旭创", "segment": "光模块", "board": "创业板"},
    "601138": {"name": "工业富联", "segment": "AI服务器", "board": "沪主板"},
    "002230": {"name": "科大讯飞", "segment": "AI应用", "board": "深主板"},
}
BACKUP = {
    "300502": {"name": "新易盛", "segment": "光模块", "board": "创业板"},
    "603986": {"name": "兆易创新", "segment": "存储芯片", "board": "沪主板"},
    "000977": {"name": "浪潮信息", "segment": "AI服务器", "board": "深主板"},
}

# Benchmarks for excess-return predictions.
BENCHMARKS = {"sh000688": "科创50", "sh000300": "沪深300"}

# Backtest window: theses start from information available on START,
# events are replayed until END; predictions resolve with data up to RESOLVE_END.
HISTORY_START = "2025-01-01"   # context the agent may read before START
START = "2026-01-01"
END = "2026-11-30"
RESOLVE_END = "2026-12-20"
