"""V3 experiment controls: root dry plan + synthetic smoke test only.

Online model execution is explicit in terminal; the dashboard never launches it.
"""
from __future__ import annotations

import subprocess
from datetime import datetime, timezone
import streamlit as st
import config as C
import v3_ui_data as ui
import root_results


def render(entries=None):
    st.subheader("受控五臂实验管理")
    st.caption("通过根目录 run_experiment.py 统一执行，共享初始判断，随后独立重估/带记忆/门控/固定权重自适应。历史工作台的原三臂和权重试算不再充当 V3 在线入口。")
    with st.container(key="tt_v3_plan"):
        x, y = st.columns(2)
        prefix = x.text_input("唯一批次前缀", value="v3-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), key="tt_v3_prefix")
        model = y.text_input("模型服务的模型名称", value="deepseek-v4-pro-0813", key="tt_v3_model")
        codes = st.multiselect("公司", list(C.UNIVERSE), default=[st.session_state.get("v4_research_company", "688256")], format_func=lambda c: C.UNIVERSE[c]["name"]+" · "+c)
        a,b,c = st.columns(3)
        replicates = int(a.number_input("重复轮数", min_value=1, max_value=20, value=1))
        seed = int(b.number_input("首轮 Seed", min_value=0, max_value=2**31-21, value=42))
        temp = float(c.number_input("Temperature", min_value=0.0, max_value=2.0, value=0.1, step=0.1))
        anon = st.checkbox("匿名化公司及任务标识")
        log = st.checkbox("保留完整请求日志（仅本机保存，不自动分享）")
        try:
            args = (prefix, model, codes, replicates, seed, temp, anon, log)
            plan = ui.experiment_command(*args)
            mock = ui.experiment_command(*args, action="mock")
            online = ui.experiment_command(*args, action="terminal_online")
        except ValueError as exc:
            st.warning(str(exc))
            plan = mock = online = None
        proc = st.session_state.get("tt_mock_proc")
        one, two = st.columns(2)
        with one:
            if st.button("生成计划（不执行）", disabled=not plan, type="primary", width="stretch"):
                try:
                    r = subprocess.run(plan, cwd=ui.ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
                    st.session_state.tt_plan = r.stdout + r.stderr
                except (OSError, subprocess.TimeoutExpired) as exc:
                    st.session_state.tt_plan = str(exc)
        with two:
            if st.button("运行无费用合成烟测", disabled=not mock or ui.active(proc), width="stretch"):
                try:
                    st.session_state.tt_mock_proc = ui.launch_local(mock, ui.ROOT/"evaluation"/f"{prefix}-dashboard-mock.log", kind="mock")
                    st.session_state.tt_mock_log = prefix
                    st.info("合成烟测已启动。模拟结果不会计入实证。")
                except (OSError, ValueError) as exc:
                    st.error(f"无法启动烟测：{exc}")
        if st.session_state.get("tt_plan"):
            st.code(st.session_state.tt_plan, language="text")
        if online:
            with st.expander("真实模型实验（手动终端执行）"):
                st.warning("真实 API 调用将产生费用。网页不会执行这条命令。请确认模型服务、密钥与数据范围后，从项目根目录在终端独立执行。每轮互不覆盖；中途失败先核对输出并用新前缀。")
                # Windows launcher typically invokes a .venv python path. list2cmdline quotes correctly.
                st.code(subprocess.list2cmdline(online), language="bash")

    @st.fragment(run_every=3)
    def refresh_status():
        proc = st.session_state.get("tt_mock_proc")
        if proc:
            if proc.poll() is None:
                st.caption("本页启动的合成烟测进程运行中。")
            else:
                st.caption(f"本页合成烟测进程已退出，返回码 {proc.poll()}；请在已保存评测核对结果。")
        statuses = ui.run_statuses()
        if statuses:
            st.dataframe(statuses, hide_index=True, width="stretch")
        else:
            st.caption("根 runs/ 暂无实验运行记录。")
    refresh_status()
    root_results.render()
