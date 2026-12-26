"""Human-readable live briefing landing page for ThesisTracker.

Default view runs purely on local cached tracking data (zero API cost, instant load).
Users can optionally click '生成 AI 深度解读' to call an OpenAI-compatible LLM once
and cache the resulting briefing locally.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import streamlit as st

import config as C
import live_tracker as lt

CACHE_PATH = C.ROOT.parent / "04_动态跟踪" / "ai_briefings.json"


def _load_ai_cache() -> dict:
    if CACHE_PATH.exists():
        try:
            return json.loads(CACHE_PATH.read_text("utf-8"))
        except Exception:
            return {}
    return {}


def _save_ai_cache(cache: dict):
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), "utf-8")


def _company_tasks(state: dict, code: str) -> list[dict]:
    tasks = state.get("tasks", {})
    items = tasks.values() if isinstance(tasks, dict) else tasks
    out = [t for t in items if isinstance(t, dict) and t.get("code") == code]
    out.sort(key=lambda t: (t.get("period", "9999"), t.get("id", "")))
    return out


def _latest_fund(state: dict, code: str) -> dict | None:
    rows = state.get("fund", {}).get(code) or []
    if not rows:
        return None
    return sorted(rows, key=lambda r: r.get("period", ""))[-1]


def _fmt_period(p: str) -> str:
    p = str(p)
    if len(p) != 8:
        return p
    y, md = p[:4], p[4:]
    label = {"0331": "一季报", "0630": "半年报", "0930": "三季报", "1231": "年报"}.get(md, md)
    return f"{y}{label}"


def _stance_for(state: dict, code: str) -> tuple[str, str, str]:
    """Return (badge_label, color_hex, one_line_summary)."""
    f = _latest_fund(state, code)
    tasks = [t for t in _company_tasks(state, code) if t.get("period") == "20261231"]
    avg_p = sum(float(t.get("p", 0.5)) for t in tasks) / len(tasks) if tasks else 0.5

    if f:
        rev = float(f.get("revenue_yoy") or 0)
        np_yoy = float(f.get("net_profit_yoy") or 0)
        gm = float(f.get("gross_margin") or 0)
        pname = _fmt_period(f.get("period", ""))
        if rev >= 25 and np_yoy >= 25:
            return (
                "偏积极", "#16a34a",
                f"{pname}营收同比 +{rev:.1f}%、净利 +{np_yoy:.1f}%，成长趋势延续（毛利率 {gm:.1f}%）。",
            )
        if rev >= 0 and np_yoy >= 0:
            return (
                "中性观察", "#ca8a04",
                f"{pname}营收 +{rev:.1f}%、净利 +{np_yoy:.1f}%，维持增长但需看后续兑现节奏。",
            )
        return (
            "谨慎关注", "#dc2626",
            f"{pname}营收 {rev:+.1f}%、净利 {np_yoy:+.1f}%，业绩承压，需留意拐点信号。",
        )

    if avg_p >= 0.6:
        return ("偏积极", "#16a34a", "历史规律偏正面，持续跟踪新一期财报披露。")
    if avg_p <= 0.4:
        return ("谨慎关注", "#dc2626", "历史兑现率偏低，建议重点关注风险因素。")
    return ("中性观察", "#ca8a04", "暂无最新结构化财报数据，保持关注。")


def _get_secret(key: str, default: str = "") -> str:
    val = os.getenv(key, "").strip()
    if val:
        return val
    try:
        return str(st.secrets.get(key, default)).strip()
    except Exception:
        return default


def _llm_configured() -> bool:
    try:
        from dotenv import load_dotenv
        load_dotenv(C.ROOT / ".env", override=False)
    except Exception:
        pass
    return bool(_get_secret("LLM_API_KEY"))


def _generate_ai_briefing(code: str, state: dict) -> str:
    """Call the configured OpenAI-compatible LLM once to write a plain-Chinese briefing."""
    from llm import LLM

    meta = C.UNIVERSE[code]
    q = state.get("quotes", {}).get(code) or {}
    f = _latest_fund(state, code) or {}
    anns = (state.get("ann", {}).get(code) or [])[:5]
    news = (state.get("news", {}).get(code) or [])[:5]
    tasks = [t for t in _company_tasks(state, code) if t.get("period") == "20261231"]

    context = {
        "company": f"{meta['name']}（{code}）",
        "segment": meta["segment"],
        "quote": q,
        "latest_financial": f,
        "recent_announcements": [{"time": a.get("time"), "title": a.get("title")} for a in anns],
        "recent_news": [{"time": n.get("time"), "title": n.get("title"), "label": n.get("label")} for n in news],
        "annual_2026_watchlist": [
            {"claim": t.get("claim"), "prob_pct": round(float(t.get("p", 0.5)) * 100, 1)}
            for t in tasks
        ],
    }
    prompt = (
        "你是一名面向普通投资者的 A 股硬科技研究助理。请严格基于以下公开数据，"
        "用通俗易懂的中文写一份简洁的跟踪简报（不超过 350 字），不要编造未提供的数字，不要给绝对买卖指令。\n\n"
        "请固定使用以下 4 个小标题（Markdown）：\n"
        "### 一句话结论\n"
        "### 最近发生了什么\n"
        "### 判断依据与主要风险\n"
        "### 下一步重点盯什么\n\n"
        f"数据如下：\n{json.dumps(context, ensure_ascii=False, indent=2)}"
    )
    llm = LLM(
        model=_get_secret("LLM_MODEL", "deepseek-chat"),
        base_url=_get_secret("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        api_key=_get_secret("LLM_API_KEY"),
        min_interval=0.2,
    )
    return llm.chat([{"role": "user", "content": prompt}], json_mode=False, tag=f"brief-{code}")


def render(worker=None):
    state = lt.read()
    last_ok = state.get("last_success") or "尚未同步"

    top_l, top_r = st.columns([4, 1], vertical_alignment="center")
    with top_l:
        st.markdown("## 今日跟踪简报")
        st.caption(
            f"覆盖 8 只 A 股硬科技股 · 最近成功同步：`{last_ok}` · "
            "默认采用本地规则秒开，点进公司后可按需生成 AI 深度解读。"
        )
    with top_r:
        if st.button("刷新公开数据", use_container_width=True):
            with st.spinner("正在拉取最新行情、公告与新闻…"):
                lt.run(manual=True)
            st.rerun()

    # Check if there are fresh alerts
    alerts = state.get("alerts") or []
    if alerts:
        newest = alerts[0]
        st.info(f"**最新提醒**：{newest.get('title') or newest.get('message', '')}（{newest.get('time', '')}）")

    # 8-company briefing cards (2 rows x 4 columns)
    codes = list(C.UNIVERSE.keys())
    if "brief_code" not in st.session_state:
        st.session_state.brief_code = codes[0]

    for start in (0, 4):
        cols = st.columns(4)
        for col, code in zip(cols, codes[start:start + 4]):
            meta = C.UNIVERSE[code]
            q = state.get("quotes", {}).get(code) or {}
            badge, color, summary = _stance_for(state, code)
            price = f"{q['price']:.2f}" if isinstance(q.get("price"), (int, float)) else "-"
            chg = q.get("change")
            chg_txt = f"{chg:+.2f}%" if isinstance(chg, (int, float)) else "-"
            chg_color = "#dc2626" if (isinstance(chg, (int, float)) and chg > 0) else "#16a34a"
            with col:
                with st.container(border=True):
                    st.markdown(
                        f"**{meta['name']}** `{code}`"
                        f"<span style='float:right;color:{color};font-weight:600;font-size:0.85em'>{badge}</span>",
                        unsafe_allow_html=True,
                    )
                    st.markdown(
                        f"<span style='font-size:1.15em;font-weight:600'>{price}</span> "
                        f"<span style='color:{chg_color};font-size:0.9em'>{chg_txt}</span> · "
                        f"<span style='color:#64748b;font-size:0.85em'>{meta['segment']}</span>",
                        unsafe_allow_html=True,
                    )
                    st.caption(summary)
                    if st.button("查看简报", key=f"open_brief_{code}", use_container_width=True):
                        st.session_state.brief_code = code
                        st.rerun()

    st.divider()

    # Selected company one-page plain-Chinese briefing
    code = st.session_state.brief_code
    meta = C.UNIVERSE[code]
    badge, color, summary = _stance_for(state, code)
    f = _latest_fund(state, code)
    q = state.get("quotes", {}).get(code) or {}
    anns = (state.get("ann", {}).get(code) or [])[:3]
    news = (state.get("news", {}).get(code) or [])[:4]
    annual_tasks = [t for t in _company_tasks(state, code) if t.get("period") == "20261231"]

    hdr_l, hdr_r = st.columns([3, 1], vertical_alignment="center")
    with hdr_l:
        with st.container(key=f"brief_hdr_{code}"):
            st.subheader(f"{meta['name']}（{code}）· {meta['segment']}　{badge}")
            st.write(summary)
    with hdr_r:
        if st.button("查看历史回放验证 →", use_container_width=True):
            st.session_state.page = "历史验证"
            st.rerun()

    # Key metrics strip
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("最新股价", f"{q['price']:.2f}" if isinstance(q.get("price"), (int, float)) else "-",
              f"{q['change']:+.2f}%" if isinstance(q.get("change"), (int, float)) else None)
    if f:
        m2.metric(f"{_fmt_period(f['period'])} 营收同比", f"{float(f['revenue_yoy']):+.1f}%")
        m3.metric("归母净利同比", f"{float(f['net_profit_yoy']):+.1f}%")
        m4.metric("销售毛利率", f"{float(f['gross_margin']):.1f}%")
    else:
        m2.metric("最新财报", "暂无")
        m3.metric("归母净利同比", "-")
        m4.metric("销售毛利率", "-")

    # Two clean columns: left = watchlist & announcements, right = news & optional AI briefing
    col_l, col_r = st.columns([1.05, 1.0])
    with col_l:
        st.markdown("#### 下一步重点盯什么（2026 年报跟踪）")
        if annual_tasks:
            for t in annual_tasks:
                prob = float(t.get("p", 0.5))
                st.write(f"**{t['claim']}** — 当前倾向概率 **{prob*100:.0f}%**")
                st.progress(min(1.0, max(0.0, prob)))
                st.caption(f"参考历史：{t.get('basis', '')}（基于已披露财报统计基线）")
        else:
            st.caption("暂无年报跟踪项。")

        st.markdown("#### 最新官方公告")
        if anns:
            for a in anns:
                title = a.get("title", "")
                url = a.get("url", "")
                t_str = str(a.get("time", ""))[:10]
                if url:
                    st.markdown(f"- `{t_str}` [{title}]({url})")
                else:
                    st.markdown(f"- `{t_str}` {title}")
        else:
            st.caption("暂无公告缓存。")

    with col_r:
        st.markdown("#### 近期新闻舆情（线索参考）")
        if news:
            for n in news:
                title = n.get("title", "")
                url = n.get("url", "")
                t_str = str(n.get("time", ""))[:10]
                lbl = n.get("label", "")
                tag = f"`{lbl}` " if lbl else ""
                if url:
                    st.markdown(f"- `{t_str}` {tag}[{title}]({url})")
                else:
                    st.markdown(f"- `{t_str}` {tag}{title}")
        else:
            st.caption("暂无新闻缓存。")

        st.markdown("#### ✨ AI 深度解读（按需生成，可缓存）")
        cache = _load_ai_cache()
        cached = cache.get(code)
        btn_label = "重新生成 AI 深度解读" if cached else "生成 AI 深度解读"
        if st.button(btn_label, key=f"gen_ai_{code}"):
            if not _llm_configured():
                st.warning(
                    "尚未检测到 `LLM_API_KEY`。请在 `03_代码与数据/` 下将 `.env.example` 复制为 `.env` "
                    "并填入 API Key（如千问 DashScope 或 DeepSeek），然后重试。"
                )
            else:
                with st.spinner("正在调用大模型整理跟踪简报…"):
                    try:
                        text = _generate_ai_briefing(code, state)
                        cache[code] = {
                            "text": text,
                            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                            "model": _get_secret("LLM_MODEL", "deepseek-chat"),
                        }
                        _save_ai_cache(cache)
                        cached = cache[code]
                    except Exception as exc:
                        st.error(f"生成失败：{exc}")
        if cached:
            st.caption(f"生成时间：{cached.get('updated_at')} · 模型：`{cached.get('model')}`")
            st.markdown(cached["text"])
        else:
            st.caption("点击上方按钮，结合最新财报、公告与新闻生成一份易懂的中文跟踪简报（仅课程研究参考，不构成投资建议）。")
