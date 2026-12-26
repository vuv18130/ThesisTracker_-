"""Editorial-grade live briefing landing page for ThesisTracker.

Features:
- Cohesive fintech hero bar with stance summary pills & resilient refresh
- Uniform-height 8-company equity watchlist cards with hover lift & active highlight
- Executive company header + 4-column custom KPI strip
- Dual institutional Plotly charts (60-day relative performance + 6-period financials)
- Pre-cached & on-demand AI deep briefing styled like a morning research note
- Interactive '情景推演' (simulate a new announcement/news and watch the agent update its thesis)
- Clean timeline cards for official announcements & news clues
"""
from __future__ import annotations

from datetime import datetime
from html import escape
import json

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
    """Return (badge_label, pill_css_class, one_line_summary)."""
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
                "偏积极", "tt-pill-pos",
                f"{pname}营收同比 +{rev:.1f}%、净利 +{np_yoy:.1f}%，高增长延续（毛利率 {gm:.1f}%）。",
            )
        if rev >= 0 and np_yoy >= 0:
            return (
                "中性观察", "tt-pill-neu",
                f"{pname}营收 +{rev:.1f}%、净利 +{np_yoy:.1f}%，保持增长但需跟踪兑现节奏。",
            )
        return (
            "谨慎关注", "tt-pill-cau",
            f"{pname}营收 {rev:+.1f}%、净利 {np_yoy:+.1f}%，短期承压，重点留意拐点信号。",
        )

    if avg_p >= 0.6:
        return ("偏积极", "tt-pill-pos", "历史规律偏正面，持续跟踪新一期财报披露。")
    if avg_p <= 0.4:
        return ("谨慎关注", "tt-pill-cau", "历史兑现率偏低，建议重点关注风险因素。")
    return ("中性观察", "tt-pill-neu", "暂无最新结构化财报数据，保持关注。")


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
    s_ret, b_ret = s_norm[-1] - 100.0, b_norm[-1] - 100.0

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=common, y=s_norm, name=f"{meta['name']} ({s_ret:+.1f}%)",
        mode="lines", line=dict(color="#08796e", width=2.6),
        fill="tozeroy", fillcolor="rgba(8,121,110,0.09)",
        hovertemplate="%{x}<br>" + meta["name"] + ": %{y:.1f}<extra></extra>",
    ))
    fig.add_trace(go.Scatter(
        x=common, y=b_norm, name=f"{bench_name} ({b_ret:+.1f}%)",
        mode="lines", line=dict(color="#8fa3b5", width=1.8, dash="dot"),
        hovertemplate="%{x}<br>" + bench_name + ": %{y:.1f}<extra></extra>",
    ))
    fig.add_hline(y=100, line_color="#d5e0e8", line_width=1)
    fig.update_layout(
        font=dict(family="Inter, Microsoft YaHei UI, sans-serif", color="#142e44", size=12),
        title=dict(text="近 60 交易日相对走势（起点 = 100）", font=dict(size=14, color="#142e44"), x=0.01),
        height=285, margin=dict(l=10, r=10, t=44, b=16),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, font=dict(size=12)),
        yaxis_title="", hovermode="x unified",
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        hoverlabel=dict(bgcolor="#ffffff", bordercolor="#cbd5e1", font=dict(color="#142e44")),
    )
    fig.update_yaxes(gridcolor="#eef3f7", zeroline=False)
    fig.update_xaxes(showgrid=False, nticks=5, linecolor="#e2e8f0")
    return fig


def _plot_financial_chart(state: dict, code: str) -> go.Figure | None:
    rows = sorted(state.get("fund", {}).get(code) or [], key=lambda r: r.get("period", ""))[-6:]
    if len(rows) < 2:
        return None
    periods = [ai.format_period(r["period"]) for r in rows]
    rev_raw = [float(r["revenue_yoy"]) if r.get("revenue_yoy") is not None else None for r in rows]
    gm_raw = [float(r["gross_margin"]) if r.get("gross_margin") is not None else None for r in rows]
    rev_plot = [max(-80.0, min(220.0, v)) if v is not None else None for v in rev_raw]
    rev_text = [f"{v:+.0f}%" if v is not None else "" for v in rev_raw]

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Bar(
            x=periods, y=rev_plot, name="营收同比 (%)",
            marker=dict(color="rgba(30,78,121,0.78)", line=dict(width=0), cornerradius=5),
            width=0.46, text=rev_text, textposition="outside", textfont=dict(size=11, color="#355066"),
            customdata=rev_raw, hovertemplate="%{x}<br>营收同比: %{customdata:.1f}%<extra></extra>",
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=periods, y=gm_raw, name="毛利率 (%)", mode="lines+markers",
            line=dict(color="#08796e", width=2.6),
            marker=dict(size=7, color="#ffffff", line=dict(color="#08796e", width=2.2)),
            hovertemplate="%{x}<br>毛利率: %{y:.1f}%<extra></extra>",
        ),
        secondary_y=True,
    )
    fig.update_layout(
        font=dict(family="Inter, Microsoft YaHei UI, sans-serif", color="#142e44", size=12),
        title=dict(text="近 6 期财报核心趋势（营收同比 & 毛利率）", font=dict(size=14, color="#142e44"), x=0.01),
        height=285, margin=dict(l=10, r=10, t=44, b=16),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, font=dict(size=12)),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        hoverlabel=dict(bgcolor="#ffffff", bordercolor="#cbd5e1", font=dict(color="#142e44")),
    )
    fig.update_yaxes(title_text="营收同比%", gridcolor="#eef3f7", zerolinecolor="#cbd5e1", secondary_y=False)
    fig.update_yaxes(title_text="毛利率%", showgrid=False, secondary_y=True)
    fig.update_xaxes(linecolor="#e2e8f0")
    return fig


def _render_feed_html(items: list[dict], kind: str) -> str:
    if not items:
        return '<div class="tt-note">暂无可用缓存。</div>'
    rows = []
    for it in items:
        t_str = escape(str(it.get("time", ""))[:10])
        title = escape(it.get("title", ""))
        url = str(it.get("url", ""))
        lbl = str(it.get("label", ""))
        tag_html = ""
        if kind == "news" and lbl:
            cls = "tt-feed-tag tt-feed-tag-risk" if "风险" in lbl else "tt-feed-tag"
            tag_html = f'<span class="{cls}">{escape(lbl)}</span>'
        link_html = (
            f'<a class="tt-feed-link" href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{title}</a>'
            if url.startswith("http") else f'<span class="tt-feed-link">{title}</span>'
        )
        rows.append(f'<div class="tt-feed-row"><span class="tt-feed-date">{t_str}</span>{tag_html}{link_html}</div>')
    return "".join(rows)


def _go_qa(code: str):
    st.session_state.watch_code = code
    st.session_state.live_company = code
    st.session_state.chat_scope = "动态跟踪"
    st.session_state.page = "投研问答"


def _go_replay(code: str):
    st.session_state.saved_company = code
    st.session_state.company = code
    st.session_state.track_view = "真实案例回放"
    st.session_state.page = "历史回测"


def _go_evidence(code: str):
    st.session_state.v4_research_company = code
    st.session_state.v4_research_section = "原文证据核查"
    st.session_state.more_sub = "受控研究与证据核查"
    st.session_state.page = "研究后台"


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

    stances = {c: _stance_for(state, c) for c in codes}
    n_pos = sum(1 for v in stances.values() if v[0] == "偏积极")
    n_neu = sum(1 for v in stances.values() if v[0] == "中性观察")
    n_cau = sum(1 for v in stances.values() if v[0] == "谨慎关注")

    # ---- Hero Overview Banner ----
    hero_l, hero_r = st.columns([5.2, 1.15], vertical_alignment="center")
    with hero_l:
        st.html(
            '<div class="tt-hero"><div>'
            '<div class="tt-hero-title">A 股硬科技 · 今日跟踪简报</div>'
            '<div class="tt-hero-sub">持续追踪财报、公告与行业舆情，将复杂披露提炼为可验证、易读懂的判断更新。</div>'
            '<div class="tt-pills">'
            f'<span class="tt-pill tt-pill-pos">偏积极 {n_pos}</span>'
            f'<span class="tt-pill tt-pill-neu">中性观察 {n_neu}</span>'
            f'<span class="tt-pill tt-pill-cau">谨慎关注 {n_cau}</span>'
            f'<span class="tt-pill tt-pill-muted">最近同步 · {escape(str(last_ok))}</span>'
            '</div></div></div>'
        )
    with hero_r:
        if st.button("刷新公开数据", key="sync_now", icon=":material/refresh:", width="stretch"):
            with st.spinner("正在同步最新行情、公告与资讯…"):
                try:
                    lt.run(manual=True)
                    st.rerun()
                except Exception as exc:
                    st.warning(f"公开接口暂不可达，已保留最新本地缓存（{type(exc).__name__}）。")

    alerts = state.get("alerts") or []
    if alerts:
        newest = alerts[-1]
        st.info(f"**最新异动提醒**：{newest.get('title') or newest.get('message', '')}（{newest.get('time', '')}）")

    # ---- Uniform 8-Company Equity Cards (2 rows x 4 cols) ----
    active_code = st.session_state.brief_code
    for start in (0, 4):
        cols = st.columns(4)
        for col, code in zip(cols, codes[start:start + 4]):
            meta = C.UNIVERSE[code]
            q = state.get("quotes", {}).get(code) or {}
            badge, pill_cls, summary = stances[code]
            price = f"¥{q['price']:.2f}" if isinstance(q.get("price"), (int, float)) else "—"
            chg = q.get("change")
            if isinstance(chg, (int, float)):
                chg_txt = f"{chg:+.2f}%"
                chg_cls = "tt-pill-up" if chg > 0 else ("tt-pill-dn" if chg < 0 else "tt-pill-flat")
            else:
                chg_txt, chg_cls = "—", "tt-pill-flat"
            is_active = (code == active_code)
            card_key = f"card_active_{code}" if is_active else f"card_{code}"
            with col:
                with st.container(key=card_key):
                    st.html(
                        '<div class="tt-card-top">'
                        f'<div><div class="tt-card-name">{escape(meta["name"])}'
                        f'<span class="tt-card-code">{code}</span></div>'
                        f'<div class="tt-card-seg">{escape(meta["segment"])}</div></div>'
                        f'<span class="tt-pill {pill_cls}">{escape(badge)}</span>'
                        '</div>'
                        '<div class="tt-card-price-row">'
                        f'<span class="tt-card-price">{price}</span>'
                        f'<span class="tt-pill {chg_cls}">{chg_txt}</span>'
                        '</div>'
                        f'<div class="tt-card-sum">{escape(summary)}</div>'
                    )
                    st.button(
                        "当前查看中" if is_active else "查看简报",
                        key=f"open_brief_{code}",
                        type="primary" if is_active else "secondary",
                        width="stretch",
                        on_click=_select_brief,
                        args=(code,),
                    )

    # ---- Executive Detail Workspace for Selected Company ----
    code = st.session_state.brief_code
    meta = C.UNIVERSE[code]
    badge, pill_cls, summary = stances[code]
    f = _latest_fund(state, code)
    q = state.get("quotes", {}).get(code) or {}
    anns = (state.get("ann", {}).get(code) or [])[:5]
    news = (state.get("news", {}).get(code) or [])[:5]
    annual_tasks = [t for t in _company_tasks(state, code) if t.get("period") == "20261231"]
    avg_prob_pct = (
        sum(float(t.get("p", 0.5)) for t in annual_tasks) / len(annual_tasks) * 100.0
        if annual_tasks else 50.0
    )

    with st.container(key=f"panel_brief_hdr_{code}"):
        hdr_l, hdr_r = st.columns([3.4, 1.4], vertical_alignment="center")
        with hdr_l:
            st.subheader(f"{meta['name']}（{code}）· {meta['segment']}", anchor=False)
            st.html(
                '<div class="tt-pills" style="margin-top:4px">'
                f'<span class="tt-pill {pill_cls}">当前倾向 · {escape(badge)}</span>'
                f'<span class="tt-pill tt-pill-muted">{escape(meta["board"])}</span>'
                f'<span class="tt-pill tt-pill-muted">2026 年报综合参考概率 {avg_prob_pct:.0f}%</span>'
                '</div>'
                f'<div class="tt-detail-sum">{escape(summary)}</div>'
            )
        with hdr_r:
            b1, b2 = st.columns(2)
            b1.button("智能问答", key=f"go_qa_{code}", type="primary", icon=":material/forum:",
                      width="stretch", on_click=_go_qa, args=(code,))
            b2.button("历史回测", key=f"go_rep_{code}", icon=":material/history:",
                      width="stretch", on_click=_go_replay, args=(code,))
            st.button("核验公告原文 →", key=f"go_ev_{code}", type="tertiary", width="stretch",
                      on_click=_go_evidence, args=(code,))

    # ---- 4-Column Custom KPI Strip ----
    p_val = f"¥{q['price']:.2f}" if isinstance(q.get("price"), (int, float)) else "—"
    p_sub = f"涨跌幅 {q['change']:+.2f}% · {str(q.get('time', ''))[:16]}" if isinstance(q.get("change"), (int, float)) else "暂无报价"
    if f:
        pname = ai.format_period(f["period"])
        r_val = f"{float(f['revenue_yoy']):+.1f}%"
        r_sub = f"{pname} · 披露日 {f.get('date', '')}"
        n_val = f"{float(f['net_profit_yoy']):+.1f}%"
        n_sub = f"{pname} 归母净利润同比"
        g_val = f"{float(f['gross_margin']):.1f}%"
        g_sub = f"{pname} 累计销售毛利率"
    else:
        r_val, r_sub = "—", "暂无财报"
        n_val, n_sub = "—", "暂无财报"
        g_val, g_sub = "—", "暂无财报"

    st.html(
        '<div class="tt-kpi-grid">'
        f'<div class="tt-kpi tt-kpi-teal"><div class="tt-kpi-label">最新股价</div><div class="tt-kpi-val">{p_val}</div><div class="tt-kpi-sub">{escape(p_sub)}</div></div>'
        f'<div class="tt-kpi tt-kpi-blue"><div class="tt-kpi-label">营业收入同比</div><div class="tt-kpi-val">{r_val}</div><div class="tt-kpi-sub">{escape(r_sub)}</div></div>'
        f'<div class="tt-kpi tt-kpi-amber"><div class="tt-kpi-label">归母净利润同比</div><div class="tt-kpi-val">{n_val}</div><div class="tt-kpi-sub">{escape(n_sub)}</div></div>'
        f'<div class="tt-kpi tt-kpi-rose"><div class="tt-kpi-label">销售毛利率</div><div class="tt-kpi-val">{g_val}</div><div class="tt-kpi-sub">{escape(g_sub)}</div></div>'
        '</div>'
    )

    # ---- Dual Institutional Charts inside White Panel Cards ----
    c_p, c_f = st.columns(2)
    with c_p:
        fig_p = _plot_price_chart(state, code)
        if fig_p is not None:
            with st.container(key=f"panel_pchart_{code}"):
                st.plotly_chart(fig_p, width="stretch", key=f"chart_price_{code}")
    with c_f:
        fig_f = _plot_financial_chart(state, code)
        if fig_f is not None:
            with st.container(key=f"panel_fchart_{code}"):
                st.plotly_chart(fig_f, width="stretch", key=f"chart_fund_{code}")

    # ---- Two-Column Editorial Reading & Interactive Lab ----
    col_l, col_r = st.columns([1.08, 1.0])
    with col_l:
        with st.container(key=f"panel_ai_box_{code}"):
            ai_hdr_l, ai_hdr_r = st.columns([3.2, 1.2], vertical_alignment="center")
            cache = _load_ai_cache()
            cached = cache.get(code)
            model_tag = f'<span class="tt-pill tt-pill-muted">{escape(str(cached.get("model", "")))}</span>' if cached else ""
            ai_hdr_l.html(
                '<div class="tt-sec-head">'
                '<span class="tt-sec-title">AI 投研简报</span>'
                f'{model_tag}</div>'
            )
            btn_label = "重新生成" if cached else "生成解读"
            if ai_hdr_r.button(btn_label, key=f"gen_ai_{code}", icon=":material/auto_awesome:", width="stretch"):
                if not ai.is_configured():
                    st.warning(
                        "尚未检测到 `LLM_API_KEY`。请在 Streamlit Cloud → `Manage app` → `Settings` → `Secrets` 配置后重试。"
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
                st.caption(f"更新于 {cached.get('updated_at')} · 基于公开财报、公告与新闻整理，仅作研究参考")
                st.markdown(cached["text"])
            else:
                st.caption("点击右上角按钮，结合最新财报、公告与新闻生成易懂的中文跟踪简报。")

        with st.container(key=f"panel_watch26_{code}"):
            st.html('<div class="tt-sec-head"><span class="tt-sec-title">2026 年报核心观察指标</span><span class="tt-sec-meta">基于已披露财报统计基线</span></div>')
            if annual_tasks:
                blocks = []
                for t in annual_tasks:
                    pct_val = max(0.0, min(100.0, float(t.get("p", 0.5)) * 100.0))
                    blocks.append(
                        '<div class="tt-watch-item">'
                        f'<div class="tt-watch-top"><span class="tt-watch-claim">{escape(t["claim"])}</span>'
                        f'<span class="tt-watch-pct">{pct_val:.0f}%</span></div>'
                        f'<div class="tt-bar-bg"><div class="tt-bar-fill" style="width:{pct_val:.1f}%"></div></div>'
                        f'<div class="tt-watch-basis">参考周期：{escape(str(t.get("basis", "")))}</div>'
                        '</div>'
                    )
                st.html("".join(blocks))
            else:
                st.caption("暂无年报跟踪项。")

    with col_r:
        with st.container(key=f"panel_sim_box_{code}"):
            st.html(
                '<div class="tt-sec-head">'
                '<span class="tt-sec-title">情景推演 · 新增披露影响评估</span>'
                '<span class="tt-pill tt-pill-muted">不改真实存档</span></div>'
            )
            st.caption("输入假设的新业绩预告或行业动态，现场观察智能体如何结合原判断增量调整。")
            presets = SCENARIO_PRESETS.get(code, [])
            text_key = f"sim_text_{code}"
            if text_key not in st.session_state and presets:
                st.session_state[text_key] = presets[0]
            if presets:
                p1, p2 = st.columns(2)
                p1.button("示例：利好超预期", key=f"pre1_{code}", width="stretch",
                          on_click=_set_preset, args=(text_key, presets[0]))
                p2.button("示例：业绩/毛利承压", key=f"pre2_{code}", width="stretch",
                          on_click=_set_preset, args=(text_key, presets[1]))
            scenario = st.text_area(
                "假设新增财务资讯 / 公告内容",
                height=88,
                key=text_key,
                label_visibility="collapsed",
                placeholder="例如：假设公司今晚预告 2026 年营收同比 +120%，但毛利率下滑至 51%…",
            )
            if st.button("推演判断更新", key=f"run_sim_{code}", type="primary", icon=":material/bolt:", width="stretch"):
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
                dp = sim_res["after_prob_pct"] - sim_res["before_prob_pct"]
                dp_cls = "tt-pill-pos" if dp > 0 else ("tt-pill-cau" if dp < 0 else "tt-pill-muted")
                watch_html = (
                    f'<div class="tt-sim-next"><b>下一步核验重点：</b>{escape(sim_res["watch_next"])}</div>'
                    if sim_res.get("watch_next") else ""
                )
                st.html(
                    '<div class="tt-sim-result">'
                    f'<div class="tt-sec-meta" style="margin-bottom:8px">{escape(sim_res["engine"])}</div>'
                    '<div class="tt-sim-grid">'
                    f'<div class="tt-sim-cell"><small>判断倾向更新</small><b>{escape(sim_res["before_stance"])} → {escape(sim_res["after_stance"])}</b></div>'
                    f'<div class="tt-sim-cell"><small>主目标兑现概率</small><b>{sim_res["after_prob_pct"]:.0f}% '
                    f'<span class="tt-pill {dp_cls}" style="font-size:11.5px;vertical-align:middle">{dp:+.1f} pp · {escape(sim_res["direction"])}</span></b></div>'
                    '</div>'
                    f'<div class="tt-sim-headline">{escape(sim_res["headline"])}</div>'
                    f'<div class="tt-sim-reason">{escape(sim_res["reasoning"])}</div>'
                    f'{watch_html}</div>'
                )

        with st.container(key=f"panel_feeds_{code}"):
            feed_tab = st.segmented_control(
                "最新资讯", ["官方公告", "新闻舆情"], default="官方公告",
                required=True, key=f"feed_tab_{code}", label_visibility="collapsed",
            )
            if feed_tab == "官方公告":
                st.html(_render_feed_html(anns, "ann"))
            else:
                st.caption("新闻标题仅作行业与舆情线索，点击标题可跳转原文。")
                st.html(_render_feed_html(news, "news"))
