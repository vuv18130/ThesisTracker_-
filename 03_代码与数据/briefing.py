"""Human-readable live briefing landing page for ThesisTracker.

Features:
- 8-company stance overview + highlighted active card
- Dual trend charts (60-day relative price performance + 6-period financials)
- Pre-cached & on-demand AI deep briefing
- Interactive '情景推演' (simulate a new announcement/news and watch the agent update its thesis)
"""
from __future__ import annotations

import json
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

import ai_helper as ai
import config as C
import live_tracker as lt

CACHE_PATH = C.ROOT.parent / "04_动态跟踪" / "ai_briefings.json"

SCENARIO_PRESETS = {
    "688256": [
        "【利好超预期】假设公司发布 2026 年报业绩预告：受国产 AI 训练芯片放量带动，全年营收同比 +125%，毛利率稳定在 57% 左右。",
        "【毛利承压风险】假设公司公告称上游先进封装涨价且大客户议价趋严，2026Q4 毛利率预计回落至 50%，全年净利增速低于预期。",
    ],
    "688041": [
        "【订单落地】假设公司公告中标某大型算力中心 35 亿元 DCU 采购合同，预计 2027Q1 起逐步确认收入。",
        "【竞争加剧】假设行业新闻指出新一代国产 GPU 加速替代，公司 DCU 均价承压，2026 年报营收增速可能回落至 40% 以内。",
    ],
    "688981": [
        "【产能利用率回升】假设公司披露 2026Q4 产能利用率升至 92%，12 英寸成熟制程报价企稳回升，毛利率改善至 28%。",
        "【资本开支折旧】假设公司上调 2027 年资本开支预算，短期折旧压力增加，市场担忧毛利率再度跌破 22%。",
    ],
    "002371": [
        "【新签订单强劲】假设公司发布自愿性公告：刻蚀与薄膜沉积设备在手订单创历史新高，2026 年全年营收同比预计加速至 +28%。",
        "【验收节奏放缓】假设下游晶圆厂扩产节奏阶段性放缓，部分设备验收推迟至 2027 年二季度，全年净利增速略低于市场预期。",
    ],
    "688008": [
        "【DDR5 渗透提速】假设公司业绩预告显示 DDR5 内存接口及 PCIe Retimer 芯片出货大增，2026 年归母净利同比 +110%，毛利率维持 66% 以上。",
        "【库存去化波动】假设海外服务器客户短期去库存，2027Q1 出货环比小幅回落，毛利率预计微降至 62%。",
    ],
    "300308": [
        "【1.6T 放量】假设北美云厂商上调 2027 年 AI 资本开支，公司 1.6T 高速光模块提前批量交付，全年业绩预告大超预期。",
        "【关税与降价压力】假设海外关税政策变动叠加 800G 光模块年度降价 15%，公司毛利率面临回落压力。",
    ],
    "601138": [
        "【AI 服务器爆发】假设公司披露 2026 年 AI 服务器营收占比突破 45%，液冷机柜出货翻倍，全年归母净利同比 +85%。",
        "【客户集中风险】假设大客户新一代 AI 机柜交付节奏延期一季度，短期营收增速预期从 55% 下修至 35%。",
    ],
    "002230": [
        "【大模型商业化提速】假设星火大模型在教育与医疗 G/B 端中标金额翻倍，回款显著改善，2026 年经营性现金流大幅转正。",
        "【研发与应收压力】假设公司公告继续加大算力研发投入且部分政企项目回款偏慢，2026 年计提减值增加，全年盈利承压。",
    ],
}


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


def _stance_for(state: dict, code: str) -> tuple[str, str, str]:
    """Return (badge_label, color_hex, one_line_summary)."""
    f = _latest_fund(state, code)
    tasks = [t for t in _company_tasks(state, code) if t.get("period") == "20261231"]
    avg_p = sum(float(t.get("p", 0.5)) for t in tasks) / len(tasks) if tasks else 0.5

    if f:
        rev = float(f.get("revenue_yoy") or 0)
        np_yoy = float(f.get("net_profit_yoy") or 0)
        gm = float(f.get("gross_margin") or 0)
        pname = ai.format_period(f.get("period", ""))
        if rev >= 25 and np_yoy >= 25:
            return (
                "偏积极", "#08796e",
                f"{pname}营收同比 +{rev:.1f}%、净利 +{np_yoy:.1f}%，高增长延续（毛利率 {gm:.1f}%）。",
            )
        if rev >= 0 and np_yoy >= 0:
            return (
                "中性观察", "#b45309",
                f"{pname}营收 +{rev:.1f}%、净利 +{np_yoy:.1f}%，保持增长但需跟踪兑现节奏。",
            )
        return (
            "谨慎关注", "#dc2626",
            f"{pname}营收 {rev:+.1f}%、净利 {np_yoy:+.1f}%，短期承压，重点留意拐点信号。",
        )

    if avg_p >= 0.6:
        return ("偏积极", "#08796e", "历史规律偏正面，持续跟踪新一期财报披露。")
    if avg_p <= 0.4:
        return ("谨慎关注", "#dc2626", "历史兑现率偏低，建议重点关注风险因素。")
    return ("中性观察", "#b45309", "暂无最新结构化财报数据，保持关注。")


def _plot_price_chart(state: dict, code: str) -> go.Figure | None:
    meta = C.UNIVERSE[code]
    bench_sym = "sh000688" if meta["board"] == "科创板" else "sh000300"
    bench_name = C.BENCHMARKS[bench_sym]
    s_daily = state.get("daily", {}).get(code) or {}
    b_daily = state.get("daily", {}).get(bench_sym) or {}
    common = sorted(s_daily.keys() & b_daily.keys())[-60:]
    if len(common) < 5:
        return None
    s0, b0 = float(s_daily[common[0]]), float(b_daily[common[0]])
    s_norm = [float(s_daily[d]) / s0 * 100.0 for d in common]
    b_norm = [float(b_daily[d]) / b0 * 100.0 for d in common]
    s_ret = s_norm[-1] - 100.0
    b_ret = b_norm[-1] - 100.0

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=common, y=s_norm, name=f"{meta['name']} ({s_ret:+.1f}%)",
        mode="lines", line=dict(color="#08796e", width=2.5),
        fill="tozeroy", fillcolor="rgba(8,121,110,0.08)",
    ))
    fig.add_trace(go.Scatter(
        x=common, y=b_norm, name=f"{bench_name} ({b_ret:+.1f}%)",
        mode="lines", line=dict(color="#94a3b8", width=1.8, dash="dot"),
    ))
    fig.add_hline(y=100, line_color="#cbd5e1", line_width=1)
    fig.update_layout(
        title=dict(text="近 60 交易日相对走势（起点 = 100）", font=dict(size=14)),
        height=270, margin=dict(l=12, r=12, t=38, b=16),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
        yaxis_title="归一化净值", hovermode="x unified",
        plot_bgcolor="white", paper_bgcolor="white",
    )
    fig.update_yaxes(gridcolor="#f1f5f9")
    fig.update_xaxes(showgrid=False, nticks=5)
    return fig


def _plot_financial_chart(state: dict, code: str) -> go.Figure | None:
    rows = sorted(state.get("fund", {}).get(code) or [], key=lambda r: r.get("period", ""))[-6:]
    if len(rows) < 2:
        return None
    periods = [ai.format_period(r["period"]) for r in rows]
    # Clip extreme YoY values for visual readability while preserving exact hover labels
    rev_raw = [float(r["revenue_yoy"]) if r.get("revenue_yoy") is not None else None for r in rows]
    gm_raw = [float(r["gross_margin"]) if r.get("gross_margin") is not None else None for r in rows]
    rev_plot = [max(-100.0, min(250.0, v)) if v is not None else None for v in rev_raw]
    rev_text = [f"{v:+.0f}%" if v is not None else "" for v in rev_raw]

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(
            x=periods, y=rev_plot, name="营收同比 (%)", marker_color="#0ea5e9", opacity=0.82,
            text=rev_text, textposition="outside",
            customdata=rev_raw, hovertemplate="%{x}<br>营收同比: %{customdata:.1f}%<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=periods, y=gm_raw, name="毛利率 (%)", mode="lines+markers",
            line=dict(color="#08796e", width=2.5), marker=dict(size=6),
            hovertemplate="%{x}<br>毛利率: %{y:.1f}%<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.update_layout(
        title=dict(text="近 6 期财报趋势（营收同比 & 毛利率）", font=dict(size=14)),
        height=270, margin=dict(l=12, r=12, t=38, b=16),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
        plot_bgcolor="white", paper_bgcolor="white",
    )
    fig.update_yaxes(title_text="营收同比%", gridcolor="#f1f5f9", secondary_y=False)
    fig.update_yaxes(title_text="毛利率%", showgrid=False, secondary_y=True)
    return fig


def _go_qa(code: str):
    st.session_state.watch_code = code
    st.session_state.live_company = code
    st.session_state.chat_scope = "动态跟踪"
    st.session_state.page = "投研问答"


def _go_replay(code: str):
    st.session_state.saved_company = code
    st.session_state.company = code
    st.session_state.page = "历史验证"


def _go_evidence(code: str):
    st.session_state.v4_research_company = code
    st.session_state.v4_research_section = "原文证据核查"
    st.session_state.page = "受控研究"


def _select_brief(code: str):
    st.session_state.brief_code = code


def _set_preset(text_key: str, text: str):
    st.session_state[text_key] = text


def render(worker=None):
    state = lt.read()
    last_ok = state.get("last_success") or "尚未同步"
    codes = list(C.UNIVERSE.keys())
    if "brief_code" not in st.session_state:
        st.session_state.brief_code = codes[0]

    # Precompute stance counts for the overview bar
    stances = {c: _stance_for(state, c) for c in codes}
    n_pos = sum(1 for v in stances.values() if v[0] == "偏积极")
    n_neu = sum(1 for v in stances.values() if v[0] == "中性观察")
    n_cau = sum(1 for v in stances.values() if v[0] == "谨慎关注")

    top_l, top_r = st.columns([4.2, 1], vertical_alignment="center")
    with top_l:
        st.markdown("## 今日跟踪简报")
        st.caption(
            f"A 股硬科技 8 强：🟢 {n_pos} 家偏积极 · 🟡 {n_neu} 家中性观察 · 🔴 {n_cau} 家谨慎关注"
            f"　｜　最近同步：`{last_ok}`"
        )
    with top_r:
        if st.button("刷新公开数据", key="sync_now", width="stretch"):
            with st.spinner("正在拉取最新行情、公告与新闻…"):
                try:
                    lt.run(manual=True)
                    st.rerun()
                except Exception as exc:
                    st.warning(f"公开接口暂不可达，已保留最新本地缓存（{type(exc).__name__}）。")

    alerts = state.get("alerts") or []
    if alerts:
        newest = alerts[-1]
        st.info(f"**最新提醒**：{newest.get('title') or newest.get('message', '')}（{newest.get('time', '')}）")

    # 8-company briefing cards (2 rows x 4 columns) with clear active highlight
    active_code = st.session_state.brief_code
    for start in (0, 4):
        cols = st.columns(4)
        for col, code in zip(cols, codes[start:start + 4]):
            meta = C.UNIVERSE[code]
            q = state.get("quotes", {}).get(code) or {}
            badge, color, summary = stances[code]
            price = f"{q['price']:.2f}" if isinstance(q.get("price"), (int, float)) else "-"
            chg = q.get("change")
            chg_txt = f"{chg:+.2f}%" if isinstance(chg, (int, float)) else "-"
            chg_color = "#dc2626" if (isinstance(chg, (int, float)) and chg > 0) else "#16a34a"
            is_active = (code == active_code)
            with col:
                with st.container(border=True):
                    marker = "▶ " if is_active else ""
                    st.markdown(
                        f"**{marker}{meta['name']}** `{code}`"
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
                    st.button(
                        "当前查看中" if is_active else "查看简报",
                        key=f"open_brief_{code}",
                        type="primary" if is_active else "secondary",
                        width="stretch",
                        on_click=_select_brief,
                        args=(code,),
                    )

    st.divider()

    # Selected company one-page plain-Chinese briefing
    code = st.session_state.brief_code
    meta = C.UNIVERSE[code]
    badge, color, summary = stances[code]
    f = _latest_fund(state, code)
    q = state.get("quotes", {}).get(code) or {}
    anns = (state.get("ann", {}).get(code) or [])[:4]
    news = (state.get("news", {}).get(code) or [])[:5]
    annual_tasks = [t for t in _company_tasks(state, code) if t.get("period") == "20261231"]
    avg_prob_pct = (
        sum(float(t.get("p", 0.5)) for t in annual_tasks) / len(annual_tasks) * 100.0
        if annual_tasks else 50.0
    )

    hdr_l, hdr_r = st.columns([3.2, 1.3], vertical_alignment="center")
    with hdr_l:
        with st.container(key=f"brief_hdr_{code}"):
            st.subheader(f"{meta['name']}（{code}）· {meta['segment']}　[{badge}]")
            st.write(summary)
    with hdr_r:
        b1, b2 = st.columns(2)
        b1.button("去问 AI 助理", key=f"go_qa_{code}", width="stretch", on_click=_go_qa, args=(code,))
        b2.button("历史回放 →", key=f"go_rep_{code}", width="stretch", on_click=_go_replay, args=(code,))
        st.button("核验公告原文 →", key=f"go_ev_{code}", width="stretch", on_click=_go_evidence, args=(code,))

    # Key metrics strip
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(
        "最新股价",
        f"{q['price']:.2f}" if isinstance(q.get("price"), (int, float)) else "-",
        f"{q['change']:+.2f}%" if isinstance(q.get("change"), (int, float)) else None,
    )
    if f:
        m2.metric(f"{ai.format_period(f['period'])} 营收同比", f"{float(f['revenue_yoy']):+.1f}%")
        m3.metric("归母净利同比", f"{float(f['net_profit_yoy']):+.1f}%")
        m4.metric("销售毛利率", f"{float(f['gross_margin']):.1f}%")
    else:
        m2.metric("最新财报", "暂无")
        m3.metric("归母净利同比", "-")
        m4.metric("销售毛利率", "-")

    # Dual visual charts: 60-day relative trend + 6-period financials
    c_p, c_f = st.columns(2)
    with c_p:
        fig_p = _plot_price_chart(state, code)
        if fig_p is not None:
            st.plotly_chart(fig_p, width="stretch", key=f"chart_price_{code}")
    with c_f:
        fig_f = _plot_financial_chart(state, code)
        if fig_f is not None:
            st.plotly_chart(fig_f, width="stretch", key=f"chart_fund_{code}")

    # Core briefing section: AI deep briefing + watchlist + announcements & news
    col_l, col_r = st.columns([1.05, 1.0])
    with col_l:
        with st.container(border=True, key=f"ai_box_{code}"):
            ai_hdr_l, ai_hdr_r = st.columns([3, 1.3], vertical_alignment="center")
            ai_hdr_l.markdown("#### ✨ AI 投研简报（人话版）")
            cache = _load_ai_cache()
            cached = cache.get(code)
            btn_label = "重新生成" if cached else "生成 AI 解读"
            if ai_hdr_r.button(btn_label, key=f"gen_ai_{code}", width="stretch"):
                if not ai.is_configured():
                    st.warning(
                        "尚未检测到 `LLM_API_KEY`。本地请在 `03_代码与数据/.env` 中配置，"
                        "公网请在 Streamlit Cloud → `Manage app` → `Settings` → `Secrets` 中配置。"
                    )
                else:
                    with st.spinner("正在调用大模型整理跟踪简报…"):
                        try:
                            text, model_used = ai.generate_briefing(code, state)
                            cache[code] = {
                                "text": text,
                                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                "model": model_used,
                            }
                            _save_ai_cache(cache)
                            cached = cache[code]
                        except Exception as exc:
                            st.error(f"生成失败：{exc}")
            if cached:
                st.caption(
                    f"生成时间：{cached.get('updated_at')} · 模型：`{cached.get('model')}` · 仅课程研究参考，不构成买卖建议"
                )
                st.markdown(cached["text"])
            else:
                st.caption("点击右上角按钮，结合最新财报、公告与新闻生成易懂的中文跟踪简报。")

        st.markdown("#### 下一步重点盯什么（2026 年报跟踪）")
        if annual_tasks:
            for t in annual_tasks:
                prob = float(t.get("p", 0.5))
                st.write(f"**{t['claim']}** — 当前参考概率 **{prob * 100:.0f}%**")
                st.progress(min(1.0, max(0.0, prob)))
                st.caption(f"统计依据：{t.get('basis', '')}")
        else:
            st.caption("暂无年报跟踪项。")

    with col_r:
        # Interactive Scenario Simulation (Killer Live Demo Feature)
        with st.container(border=True, key=f"sim_box_{code}"):
            st.markdown("#### ⚡ 情景推演：模拟新资讯到来，现场看智能体「改主意」")
            st.caption("输入一条假设的新业绩预告/行业新闻，演示智能体如何结合原有判断增量更新（不修改真实存档）。")
            presets = SCENARIO_PRESETS.get(code, [])
            text_key = f"sim_text_{code}"
            if text_key not in st.session_state and presets:
                st.session_state[text_key] = presets[0]
            if presets:
                p1, p2 = st.columns(2)
                p1.button("试一试：利好超预期", key=f"pre1_{code}", width="stretch",
                          on_click=_set_preset, args=(text_key, presets[0]))
                p2.button("试一试：业绩/毛利承压", key=f"pre2_{code}", width="stretch",
                          on_click=_set_preset, args=(text_key, presets[1]))
            scenario = st.text_area(
                "假设新增财务资讯 / 公告内容",
                height=86,
                key=text_key,
                placeholder="例如：假设公司今晚预告 2026 年营收同比 +120%，但毛利率下滑至 51%…",
            )
            if st.button("推演判断更新", key=f"run_sim_{code}", type="primary", width="stretch"):
                if not scenario.strip():
                    st.warning("请先输入一条假设资讯或点击上方示例。")
                else:
                    with st.spinner("正在结合当前基准与新资讯推演判断更新…"):
                        try:
                            res = ai.simulate_update(code, state, badge, avg_prob_pct, scenario.strip())
                            st.session_state[f"sim_res_{code}"] = res
                        except Exception as exc:
                            st.error(f"推演失败：{exc}")

            sim_res = st.session_state.get(f"sim_res_{code}")
            if sim_res:
                st.caption(f"引擎：{sim_res['engine']} ｜ 情景推演结果（不写入历史档案）")
                s1, s2 = st.columns(2)
                s1.metric("判断倾向更新", sim_res["after_stance"],
                          f"原：{sim_res['before_stance']}")
                dp = sim_res["after_prob_pct"] - sim_res["before_prob_pct"]
                s2.metric("主目标兑现概率", f"{sim_res['after_prob_pct']:.0f}%",
                          f"{dp:+.1f} pp（{sim_res['direction']}）")
                st.success(f"**{sim_res['headline']}**")
                st.write(sim_res["reasoning"])
                if sim_res.get("watch_next"):
                    st.caption(f"下一步核验重点：{sim_res['watch_next']}")

        st.markdown("#### 最新官方公告")
        if anns:
            for a in anns:
                title, url, t_str = a.get("title", ""), a.get("url", ""), str(a.get("time", ""))[:10]
                st.markdown(f"- `{t_str}` [{title}]({url})" if url else f"- `{t_str}` {title}")
        else:
            st.caption("暂无公告缓存。")

        st.markdown("#### 近期新闻舆情（线索参考）")
        if news:
            for n in news:
                title, url, t_str = n.get("title", ""), n.get("url", ""), str(n.get("time", ""))[:10]
                lbl = f"`{n['label']}` " if n.get("label") else ""
                st.markdown(f"- `{t_str}` {lbl}[{title}]({url})" if url else f"- `{t_str}` {lbl}{title}")
        else:
            st.caption("暂无新闻缓存。")
