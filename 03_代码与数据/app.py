"""Unified 4-tab ThesisTracker workspace: 今日简报 · 投研问答 · 历史回测 · 研究后台."""
from html import escape
import sys
import streamlit as st
import live_ui
import config as C
import dashboard_data as data

st.set_page_config(page_title="ThesisTracker · 硬科技投研智能体工作台", layout="wide")
st.html(C.ROOT / "style.css")
worker = live_ui.start_worker() if "--auto-sync" in sys.argv else None

# Direct Streamlit Cloud starts do not run the Windows launcher. Seed only
# missing archived batches, without fetching anything or calling a model.
try:
    from start_dashboard import seed_history
    seed_history(C.ROOT.parent, C.RUNS)
    if not (C.RUNS / "sim-adaptive").exists() and (C.RUNS / "pro-stateless/meta.json").exists():
        from adaptive import build
        build()
except (OSError, KeyError, ValueError) as error:
    st.warning(f"历史归档恢复未完成：{escape(str(error))}")

brand, nav = st.columns([3.2, 6.8], vertical_alignment="center")
brand.html(
    '<div class="tt-mark"><span class="tt-logo">T</span><b>ThesisTracker</b>'
    '<small>A 股硬科技投研智能体</small></div>'
)
pages = ["今日简报", "投研问答", "历史回测", "研究后台"]
page = nav.segmented_control(
    "工作区", pages, default="今日简报", required=True,
    key="page", wrap=True, label_visibility="collapsed",
)
st.html('<div class="tt-rule"></div>')
if st.session_state.get("last_page") != page:
    st.html('''<script>requestAnimationFrame(() => {
        document.querySelector('[data-testid="stMain"]')?.scrollTo({top:0,behavior:'instant'});
    });</script>''', unsafe_allow_javascript=True)
st.session_state.last_page = page
entries, warnings = data.catalog()
if warnings:
    st.warning("以下批次元数据无法读取，已跳过：" + "、".join(warnings))

try:
    if page == "今日简报":
        import briefing
        briefing.render(worker)
    elif page == "投研问答":
        import dialogue
        mode = st.segmented_control(
            "对话范围", ["动态跟踪", "历史回放"],
            default=st.session_state.get("chat_scope", "动态跟踪"),
            required=True, key="scope", label_visibility="collapsed",
        )
        st.session_state.chat_scope = mode
        if mode == "动态跟踪":
            live_ui.chat()
        elif entries:
            dialogue.render(entries)
        else:
            st.info("暂无完整历史批次。")
    elif page == "历史回测":
        import track_record
        track_record.render(entries)
    else:
        st.html(
            '<div class="tt-lab-banner">'
            '<b>研究与数据后台</b> — 面向课程评委与组内研究员的进阶核查工具：'
            '原文证据逐页审计、五臂受控实验、128 项前瞻登记与原始行情同步。'
            '</div>'
        )
        sub_options = ["受控研究与证据核查", "多组实验对比", "2027 前瞻任务表", "原始行情与同步", "历史实验管理"]
        default_sub = st.session_state.get("more_sub", sub_options[0])
        if default_sub not in sub_options:
            default_sub = sub_options[0]
        sub = st.segmented_control(
            "后台模块", sub_options, default=default_sub,
            required=True, key="more_sub", wrap=True, label_visibility="collapsed",
        )
        if sub == "受控研究与证据核查":
            import advanced_research
            advanced_research.render(entries)
        elif sub == "多组实验对比":
            if entries:
                import comparison
                comparison.render(entries)
            else:
                st.info("暂无完整历史批次。")
        elif sub == "2027 前瞻任务表":
            live_ui.tasks_page()
            st.caption("统计基线前瞻登记；独立证据驱动任务见「受控研究与证据核查」。")
        elif sub == "原始行情与同步":
            import home
            home.render(entries, worker)
        else:
            st.caption("历史工作台的三臂与权重试算；正式同条件五臂见「受控研究与证据核查」。")
            import manager
            manager.render(entries)
except (ValueError, KeyError, OSError, ImportError) as error:
    st.error(f"当前数据无法加载：{escape(str(error))}。请检查数据和依赖。")
