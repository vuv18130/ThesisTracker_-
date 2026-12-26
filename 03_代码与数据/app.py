"""Local ThesisTracker research workspace."""
from html import escape

import sys
import streamlit as st
import live_ui

import config as C
import dashboard_data as data


st.set_page_config(page_title='ThesisTracker · 投研简报与跟踪工作台', layout='wide')
st.html(C.ROOT / 'style.css')
worker = live_ui.start_worker() if '--auto-sync' in sys.argv else None
brand, nav = st.columns([3, 7], vertical_alignment='center')
brand.html('<div class="tt-mark"><span class="tt-logo">T</span><b>ThesisTracker</b><small>实时投研简报</small></div>')
page = nav.segmented_control(
    '工作区',
    ['实时简报', '投研问答', '历史验证', '更多'],
    default='实时简报',
    required=True,
    key='page',
    wrap=True,
    label_visibility='collapsed',
)
st.html('<div class="tt-rule"></div>')
if st.session_state.get('last_page', page) != page:
    # Streamlit retains the entire viewport scroll position when switching workspaces.
    st.html('''<script>requestAnimationFrame(() => {
        document.querySelector('[data-testid="stMain"]')?.scrollTo({top:0,behavior:'instant'});
    });</script>''', unsafe_allow_javascript=True)
st.session_state.last_page = page
entries, warnings = data.catalog()
if warnings:
    st.warning('以下批次的元数据无法读取，已跳过：' + '、'.join(warnings))

try:
    if page == '实时简报':
        import briefing
        briefing.render(worker)
    elif page == '投研问答':
        import dialogue
        mode = st.segmented_control(
            '对话范围', ['动态跟踪', '历史回放'],
            default=st.session_state.get('chat_scope', '动态跟踪'),
            required=True, key='scope', label_visibility='collapsed',
        )
        st.session_state.chat_scope = mode
        if mode == '动态跟踪':
            live_ui.chat()
        else:
            dialogue.render(entries)
    elif page == '历史验证':
        if not entries:
            st.info('暂无完整历史批次。请检查 runs 文件夹。')
        else:
            import replay
            replay.render(entries)
    else:
        sub = st.segmented_control(
            '更多功能',
            ['实验对比', '全部前瞻任务', '原始行情与同步', '实验管理'],
            default=st.session_state.get('more_sub', '实验对比'),
            required=True,
            key='more_sub',
            wrap=True,
            label_visibility='collapsed',
        )
        if sub == '实验对比':
            import comparison
            comparison.render(entries)
        elif sub == '全部前瞻任务':
            live_ui.tasks_page()
        elif sub == '原始行情与同步':
            import home
            home.render(entries, worker)
        else:
            import manager
            manager.render(entries)
except (ValueError, KeyError, OSError) as error:
    st.error(f'当前数据无法加载：{escape(str(error))}。请检查批次和数据文件，或选择其他批次。')
