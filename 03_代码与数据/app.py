"""Unified briefing-first workbench; research data and live ledgers stay separate."""
from html import escape
import sys
import streamlit as st
import live_ui
import config as C
import dashboard_data as data

st.set_page_config(page_title="ThesisTracker · 投研简报与研究工作台", layout="wide")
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

brand, nav = st.columns([3, 7], vertical_alignment="center")
brand.html('<div class="tt-mark"><span class="tt-logo">T</span><b>ThesisTracker</b><small>投研简报与研究工作台</small></div>')
pages = ["实时简报", "投研问答", "历史验证", "研究成果", "受控研究", "更多"]
page = nav.segmented_control("工作区", pages, default="实时简报", required=True,
                             key="page", wrap=True, label_visibility="collapsed")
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
    if page == "实时简报":
        import briefing
        briefing.render(worker)
    elif page == "投研问答":
        import dialogue
        mode = st.segmented_control("对话范围", ["动态跟踪", "历史回放"],
                                    default=st.session_state.get("chat_scope", "动态跟踪"),
                                    required=True, key="scope", label_visibility="collapsed")
        st.session_state.chat_scope = mode
        if mode == "动态跟踪":
            live_ui.chat()
        elif entries:
            dialogue.render(entries)
        else:
            st.info("暂无完整历史批次。")
    elif page == "历史验证":
        if entries:
            import replay
            replay.render(entries)
        else:
            st.info("暂无完整历史批次。请检查历史归档。")
    elif page == "研究成果":
        import research_results
        research_results.render()
    elif page == "受控研究":
        import advanced_research
        advanced_research.render(entries)
    else:
        sub = st.segmented_control("更多功能", ["实验对比", "全部前瞻任务", "原始行情与同步", "实验管理"],
                                   default=st.session_state.get("more_sub", "实验对比"), required=True, key="more_sub", wrap=True,
                                   label_visibility="collapsed")
        if sub == "实验对比" and entries:
            import comparison
            comparison.render(entries)
        elif sub == "全部前瞻任务":
            live_ui.tasks_page()
            st.caption("统计基线前瞻登记；独立证据驱动任务见「受控研究」。")
        elif sub == "原始行情与同步":
            import home
            home.render(entries, worker)
        elif sub == "实验管理":
            st.caption("历史工作台的三臂与权重试算；正式同条件五臂见「受控研究」。")
            import manager
            manager.render(entries)
        else:
            st.info("暂无完整历史批次。")
except (ValueError, KeyError, OSError, ImportError) as error:
    st.error(f"当前数据无法加载：{escape(str(error))}。请检查数据和依赖。")
