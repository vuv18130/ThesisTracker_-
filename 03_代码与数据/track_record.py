"""Track Record ('历史回测') hub combining case replay & full research synthesis."""
from __future__ import annotations

from html import escape
import streamlit as st

import v3_ui_data as ui


def _render_overview_cards():
    report_path = ui.ROOT / "docs" / "final" / "ThesisTracker_课程研究报告.html"
    demo_path = ui.ROOT / "ThesisTracker_寒武纪离线证据回放.html"

    hero_l, hero_r = st.columns([4.6, 1.8], vertical_alignment="center")
    with hero_l:
        st.html(
            '<div class="tt-hero"><div>'
            '<div class="tt-hero-title">历史回测验证 · 预测质量与更新分析</div>'
            '<div class="tt-hero-sub">'
            '基于 2026 年 8 家硬科技公司 46 次财报与公告按时间顺序回放（严格隔离未来信息），'
            '到期由程序自动核对真实结果，量化评估持续跟踪与判断更新的有效性。'
            '</div>'
            '<div class="tt-pills">'
            '<span class="tt-pill tt-pill-pos">8 家硬科技 · 126 条可验证命题</span>'
            '<span class="tt-pill tt-pill-muted">严格时间闸门 · 零未来泄露</span>'
            '<span class="tt-pill tt-pill-muted">程序自动算分 · 非模型自评</span>'
            '</div></div></div>'
        )
    with hero_r:
        if report_path.is_file():
            st.download_button(
                "下载完整研究报告",
                report_path.read_bytes(),
                file_name=report_path.name,
                mime="text/html",
                icon=":material/description:",
                width="stretch",
                on_click="ignore",
            )
        if demo_path.is_file():
            st.download_button(
                "下载寒武纪离线演示",
                demo_path.read_bytes(),
                file_name=demo_path.name,
                mime="text/html",
                icon=":material/play_circle:",
                width="stretch",
                on_click="ignore",
            )

    st.html(
        '<div class="tt-takeaway-grid">'
        '<div class="tt-takeaway tt-takeaway-teal">'
        '<div class="tt-takeaway-tag">结论 01 · 持续更新有效</div>'
        '<div class="tt-takeaway-big">误差下降 58.4%</div>'
        '<div class="tt-takeaway-desc">'
        '在 2026 年 8 家公司共同 80 个命题上，持续更新把概率误差（Brier）从静态报告的 '
        '<b>0.2682</b> 降到 <b>0.1115</b>；同口径财报判断准确率从 <b>52.8% → 88.9%</b>。'
        '</div></div>'
        '<div class="tt-takeaway tt-takeaway-blue">'
        '<div class="tt-takeaway-tag">结论 02 · 每条依据可查证</div>'
        '<div class="tt-takeaway-big">246 / 246 命中原页</div>'
        '<div class="tt-takeaway-desc">'
        '全部 <b>246</b> 条历史引用均在公告 PDF 原页逐字核验通过，另完成 <b>320</b> 项首发财报指标复算。'
        '（注：引用真实不等于推理永不出错，下方案例保留了真实错例供复盘。）'
        '</div></div>'
        '<div class="tt-takeaway tt-takeaway-amber">'
        '<div class="tt-takeaway-tag">结论 03 · 稳定与锚定权衡</div>'
        '<div class="tt-takeaway-big">翻转减少 63%</div>'
        '<div class="tt-takeaway-desc">'
        '带记忆的增量更新将观点方向翻转从 <b>75 次</b>降至 <b>28 次</b>，单次更新方向正确率达 <b>81.0%</b>；'
        '同时识别出记忆锚定效应，并进一步对比了证据门控与权重折中策略。'
        '</div></div>'
        '</div>'
    )


def render(entries):
    _render_overview_cards()

    default_view = st.session_state.get("track_view", "真实案例回放")
    if default_view not in ("真实案例回放", "完整评测与图表"):
        default_view = "真实案例回放"
    view = st.segmented_control(
        "查看方式",
        ["真实案例回放", "完整评测与图表"],
        default=default_view,
        required=True,
        key="track_view",
        label_visibility="collapsed",
    )

    if view == "真实案例回放":
        st.caption("拖动下方时间轴，直观观看智能体如何在每次财报/公告到来时调整概率，以及到期后的真实结算结果。")
        if entries:
            import replay
            replay.render(entries)
        else:
            st.info("暂无完整历史批次。请检查历史归档。")
    else:
        st.caption("以下展示 8 家公司历史全量评测与寒武纪同条件五臂受控试跑的完整统计、提前期收敛曲线与典型案例。")
        import research_results
        research_results.render()
