"""Shared fast-LLM helper for interactive briefings, scenario simulation, and Q&A.

Reads credentials from .env or Streamlit Cloud st.secrets, and automatically picks a
fast interactive model (e.g. qwen-max on DashScope) unless LLM_CHAT_MODEL is overridden.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import config as C


def get_secret(key: str, default: str = "") -> str:
    try:
        from dotenv import load_dotenv
        load_dotenv(C.ROOT / ".env", override=False)
    except Exception:
        pass
    val = os.getenv(key, "").strip()
    if val:
        return val
    try:
        import streamlit as st
        return str(st.secrets.get(key, default)).strip()
    except Exception:
        return default


def is_configured() -> bool:
    return bool(get_secret("LLM_API_KEY"))


def interactive_model() -> str:
    """Return a low-latency model for live web interactions."""
    explicit = get_secret("LLM_CHAT_MODEL")
    if explicit:
        return explicit
    base = get_secret("LLM_BASE_URL", "")
    model = get_secret("LLM_MODEL", "deepseek-chat")
    # deepseek-v4-pro / reasoner models take 2-4 min per call; use qwen-plus for fast UI.
    if "dashscope" in base.lower() and ("pro" in model.lower() or "reasoner" in model.lower()):
        return "qwen-plus"
    return model


def make_client():
    from llm import LLM
    return LLM(
        model=interactive_model(),
        base_url=get_secret("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        api_key=get_secret("LLM_API_KEY"),
        min_interval=0.2,
    )


def format_period(p: str) -> str:
    p = str(p)
    if len(p) != 8:
        return p
    y, md = p[:4], p[4:]
    return y + {"0331": "一季报", "0630": "半年报", "0930": "三季报", "1231": "年报"}.get(md, md)


def company_context(state: dict, code: str) -> dict:
    """Build a compact, grounded JSON snapshot of one company for LLM prompting."""
    meta = C.UNIVERSE[code]
    q = state.get("quotes", {}).get(code) or {}
    funds = sorted(state.get("fund", {}).get(code) or [], key=lambda r: r.get("period", ""))[-4:]
    anns = (state.get("ann", {}).get(code) or [])[:6]
    news = (state.get("news", {}).get(code) or [])[:6]
    tasks = state.get("tasks", {})
    items = tasks.values() if isinstance(tasks, dict) else tasks
    watch = sorted(
        [t for t in items if isinstance(t, dict) and t.get("code") == code and t.get("period") in ("20261231", "20270331")],
        key=lambda t: (t.get("period", ""), t.get("id", "")),
    )
    return {
        "company": f"{meta['name']}（{code}）",
        "segment": meta["segment"],
        "board": meta["board"],
        "latest_quote": q,
        "recent_financials": [
            {
                "period": format_period(r.get("period", "")),
                "announce_date": r.get("date"),
                "revenue_yoy_pct": round(float(r["revenue_yoy"]), 2) if r.get("revenue_yoy") is not None else None,
                "net_profit_yoy_pct": round(float(r["net_profit_yoy"]), 2) if r.get("net_profit_yoy") is not None else None,
                "gross_margin_pct": round(float(r["gross_margin"]), 2) if r.get("gross_margin") is not None else None,
            }
            for r in funds
        ],
        "recent_announcements": [{"time": str(a.get("time", ""))[:10], "title": a.get("title", "")} for a in anns],
        "recent_news": [
            {"time": str(n.get("time", ""))[:10], "label": n.get("label", ""), "title": n.get("title", "")}
            for n in news
        ],
        "watchlist_predictions": [
            {"claim": t.get("claim"), "prob_pct": round(float(t.get("p", 0.5)) * 100, 1)}
            for t in watch[:6]
        ],
    }


def generate_briefing(code: str, state: dict) -> tuple[str, str]:
    """Generate a plain-Chinese research briefing. Returns (markdown_text, model_name)."""
    ctx = company_context(state, code)
    prompt = (
        "你是一名面向普通投资者的 A 股硬科技研究助理。请严格基于以下公开数据，"
        "用通俗、克制、有条理的中文写一份简明跟踪简报（260～380 字），"
        "严禁编造未提供的数字，严禁给出具体买入/卖出指令或目标价。\n\n"
        "请固定使用以下 4 个 Markdown 小标题：\n"
        "#### 一句话结论\n"
        "#### 最近发生了什么\n"
        "#### 核心亮点与主要风险\n"
        "#### 下一步重点盯什么\n\n"
        f"公开数据如下：\n{json.dumps(ctx, ensure_ascii=False, indent=2)}"
    )
    client = make_client()
    text = client.chat([{"role": "user", "content": prompt}], json_mode=False, tag=f"brief-{code}")
    return text.strip(), client.model


def simulate_update(code: str, state: dict, current_stance: str, base_prob_pct: float,
                    scenario_text: str) -> dict:
    """Simulate how the agent updates its thesis given a hypothetical new disclosure/news.

    Uses LLM when configured; falls back gracefully to a transparent local heuristic otherwise.
    """
    if is_configured():
        from llm import parse_json
        ctx = company_context(state, code)
        prompt = (
            "你是一名严谨的 A 股硬科技投研智能体，正在执行【情景推演】（模拟一条尚未发生的假设资讯到来后，"
            "判断该如何更新）。请基于公司当前基准数据与假设新资讯，输出单一合法 JSON 对象（不要代码围栏）：\n"
            "{\n"
            '  "after_stance": "偏积极 | 中性观察 | 谨慎关注",\n'
            '  "after_prob_pct": 0到100之间的数字（代表 2026 年报主目标兑现概率的更新值）,\n'
            '  "direction": "上调 | 维持 | 下调",\n'
            '  "headline": "不超过28字的一句话判断更新结论",\n'
            '  "reasoning": "80~140字通俗解释：新资讯如何验证或动摇原有逻辑，是否需要警惕过度反应",\n'
            '  "watch_next": "不超过50字的下一步核验重点"\n'
            "}\n\n"
            f"当前基准倾向：{current_stance}；当前参考兑现概率：{base_prob_pct:.0f}%\n"
            f"公司实时公开数据：\n{json.dumps(ctx, ensure_ascii=False)}\n\n"
            f"【假设新增资讯】：{scenario_text}"
        )
        client = make_client()
        raw = client.chat([{"role": "user", "content": prompt}], json_mode=True, tag=f"sim-{code}")
        data = parse_json(raw)
        after_p = float(data.get("after_prob_pct", base_prob_pct))
        after_p = max(5.0, min(95.0, round(after_p, 1)))
        return {
            "engine": f"AI 模型推演（{client.model}）",
            "before_stance": current_stance,
            "after_stance": str(data.get("after_stance") or current_stance),
            "before_prob_pct": round(base_prob_pct, 1),
            "after_prob_pct": after_p,
            "direction": str(data.get("direction") or "维持"),
            "headline": str(data.get("headline") or "已根据假设情景完成判断更新"),
            "reasoning": str(data.get("reasoning") or ""),
            "watch_next": str(data.get("watch_next") or ""),
        }

    # Local fallback heuristic when no API key is configured
    pos_kw = ("超预期", "预增", "大单", "翻倍", "突破", "量产", "上调", "高增", "扭亏", "回升")
    neg_kw = ("下滑", "低于预期", "预减", "亏损", "制裁", "减持", "毛利率降", "承压", "推迟", "砍单", "下调", "降至")
    pos_hits = sum(k in scenario_text for k in pos_kw)
    neg_hits = sum(k in scenario_text for k in neg_kw)
    delta = (pos_hits - neg_hits) * 8.0
    if delta == 0:
        delta = 4.0 if "+" in scenario_text else (-4.0 if "-" in scenario_text else 0.0)
    after_p = max(10.0, min(90.0, round(base_prob_pct + delta, 1)))
    if delta >= 4:
        direction, after_stance = "上调", "偏积极"
    elif delta <= -4:
        direction, after_stance = "下调", ("谨慎关注" if after_p < 45 else "中性观察")
    else:
        direction, after_stance = "维持", current_stance
    return {
        "engine": "本地规则推演（配置 API Key 后自动切换大模型深度推演）",
        "before_stance": current_stance,
        "after_stance": after_stance,
        "before_prob_pct": round(base_prob_pct, 1),
        "after_prob_pct": after_p,
        "direction": direction,
        "headline": f"新资讯信号偏{'正面' if delta > 0 else '负面' if delta < 0 else '中性'}，参考概率{direction}至 {after_p:.0f}%",
        "reasoning": (
            f"在假设情景「{scenario_text[:60]}」下，识别到积极信号 {pos_hits} 项、风险/负面信号 {neg_hits} 项。"
            "参考历史记忆更新机制，单条新资讯会触发适度修正，但仍需等待正式定期报告或公告全文确认，避免过度反应。"
        ),
        "watch_next": "重点跟踪正式公告原文中的营收、毛利率与订单落地口径是否一致。",
    }


def answer_live_llm(state: dict, focus_code: str, question: str,
                    history: list[tuple[str, str, str]]) -> tuple[str, str]:
    """Answer free-form investment questions grounded in the live tracking snapshot."""
    # Include brief overview of all 8 companies (for cross-company comparisons) + full detail for focus_code
    overview = []
    mentioned = [c for c in C.UNIVERSE if C.UNIVERSE[c]["name"] in question or c in question]
    detail_codes = list(dict.fromkeys([focus_code, *mentioned]))[:3]

    for c, meta in C.UNIVERSE.items():
        q = state.get("quotes", {}).get(c) or {}
        fs = sorted(state.get("fund", {}).get(c) or [], key=lambda r: r.get("period", ""))
        lf = fs[-1] if fs else {}
        overview.append({
            "code": c, "name": meta["name"], "segment": meta["segment"],
            "price": q.get("price"), "change_pct": q.get("change"),
            "latest_period": format_period(lf.get("period", "")) if lf else None,
            "revenue_yoy_pct": round(float(lf["revenue_yoy"]), 2) if lf.get("revenue_yoy") is not None else None,
            "net_profit_yoy_pct": round(float(lf["net_profit_yoy"]), 2) if lf.get("net_profit_yoy") is not None else None,
            "gross_margin_pct": round(float(lf["gross_margin"]), 2) if lf.get("gross_margin") is not None else None,
        })

    details = {c: company_context(state, c) for c in detail_codes}
    sys_msg = (
        "你是 ThesisTracker 投研智能体，服务于关注 A 股 8 家硬科技企业的普通投资者与研究员。\n"
        "回答原则：\n"
        "1. 严格依据下方提供的实时缓存数据（行情、多期财报、公告、新闻、2026/2027 统计跟踪项）作答，绝不编造数字或未发生的事件；\n"
        "2. 用通俗易懂、结构清晰的中文直接回答（控制在 250 字以内），支持跨公司横向对比与风险拆解；\n"
        "3. 明确区分「已披露财报事实」「新闻线索」与「统计概率估计」；不提供买卖指令或目标价。\n\n"
        f"【8 家公司概览】：{json.dumps(overview, ensure_ascii=False)}\n"
        f"【当前聚焦公司详细资料】：{json.dumps(details, ensure_ascii=False)}"
    )
    msgs = [{"role": "system", "content": sys_msg}]
    for old_q, old_a, _ in history[-4:]:
        msgs.append({"role": "user", "content": old_q})
        msgs.append({"role": "assistant", "content": old_a[:400]})
    msgs.append({"role": "user", "content": question})

    client = make_client()
    reply = client.chat(msgs, json_mode=False, tag=f"qa-{focus_code}")
    return reply.strip(), client.model
