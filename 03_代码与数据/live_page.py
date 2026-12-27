"""Current-day monitoring. Periodic refresh is strictly local file reading."""
from __future__ import annotations

import subprocess
import sys
import streamlit as st
import v3_ui_data as ui


def rows(values, columns):
    items = ui.objects(values)
    result = []
    for item in items:
        row = {}
        for title, keys in columns:
            if isinstance(keys, str):
                keys = (keys,)
            value = next((item[k] for k in keys if item.get(k) is not None), None)
            if "时间" in title or "日期" in title:
                value = ui.display_time(value)
            elif isinstance(value, (list, dict)):
                value = str(value)
            row[title] = value
        result.append(row)
    return result


def show_table(values, columns, empty):
    table = rows(values, columns)
    if table:
        st.dataframe(table, width="stretch", hide_index=True)
    else:
        st.caption(empty)


def start(watch, *, max_calls=None, authorized=False):
    if ui.active(st.session_state.get("tt_live_proc")):
        st.warning("本页面已有跟踪进程，请等待运行结束或停止后重试。")
        return
    if not (ui.ROOT / "live_engine.py").is_file():
        st.error("未找到实时引擎 live_engine.py；请使用完整 V3 目录。")
        return
    try:
        if max_calls is not None:
            proc = ui.launch_local(ui.live_model_command(max_calls), ui.LIVE / "dashboard_tracking.log",
                                   kind="live_model", authorized=authorized)
            st.session_state.tt_live_action = "显式授权模型跟踪"
            st.session_state.tt_reset_model_consent = True
        else:
            proc = ui.launch_local(ui.live_command(watch), ui.LIVE / "dashboard_tracking.log", kind="tracking")
            st.session_state.tt_live_action = "连续跟踪" if watch else "一次扫描"
        st.session_state.tt_live_proc = proc
        st.session_state.tt_proc_was_running = True
        st.rerun()
    except (OSError, ValueError) as exc:
        st.error(f"无法启动本地跟踪进程：{exc}")


def render():
    st.subheader("实时跟踪 · 中国标准时间")
    st.caption("真实时间来自本机时钟（UTC+8）。网页每 3 秒读取本地跟踪状态；页面打开或刷新不会自行联网，也不会调用付费模型。")
    first, refresh_button = st.columns([4,1])
    fixture = first.toggle("查看独立演示测试状态（不是实时数据）", value=False, key="tt_live_fixture")
    refresh_button.button("刷新页面", width="stretch", key="tt_live_manual_refresh")
    left, mid, right = st.columns(3)
    proc = st.session_state.get("tt_live_proc")
    running = ui.active(proc)
    engine_lock = (ui.LIVE / "state.lock").exists()
    with left:
        if st.button("启动公开披露自动跟踪", type="primary", disabled=fixture or running or engine_lock, width="stretch"):
            start(True)
    with mid:
        if st.button("立即扫描一次公告", disabled=fixture or running or engine_lock, width="stretch"):
            start(False)
    with right:
        if st.button("停止本页启动的后台进程", disabled=not running, width="stretch"):
            try:
                result=subprocess.run([sys.executable,"live_engine.py","--stop"], cwd=ui.ROOT, capture_output=True,text=True,timeout=20)
                if result.returncode:
                    st.warning("停止请求失败，请在项目根目录运行 python live_engine.py --stop 排查。")
                else:
                    st.info("已请求优雅停止。可能需等待当前公开请求完成；上一次成功保存的数据仍可阅读。")
            except (OSError, subprocess.TimeoutExpired) as exc:
                st.warning(f"无法发送停止请求：{exc}")
    st.caption("点击启动或扫描将连接公开披露源；费用为零模型调用。后台公开跟踪与历史受控实验独立。")
    if engine_lock and not running:
        st.caption("检测到独立跟踪锁：其他终端可能正在跟踪。若进程已确认终止且为遗留锁，请按实时引擎说明处理；本页不强制删除。")
    with st.expander("高级：显式授权实时模型跟踪（可能产生费用）"):
        st.write("仅使用已配置在根 .env 或本机环境变量中的模型服务。不会读取给你看的密钥、不会自动补额。开启后后台才会将新公告依据及预测任务发送至已配置模型。")
        fingerprint = ui.model_config_fingerprint()
        st.caption("模型服务已配置（密钥不显示）" if fingerprint else "未检测到完整本机模型配置；请在项目根 .env 或环境中配置 LLM_API_KEY、LLM_MODEL、LLM_BASE_URL。")
        budget = int(st.number_input("本次进程最多模型调用次数", min_value=1, max_value=20, value=8, key="tt_live_call_budget"))
        scope = (budget, fingerprint, bool(fixture), bool(running), bool(engine_lock))
        if st.session_state.get("tt_live_model_scope") != scope or st.session_state.pop("tt_reset_model_consent", False):
            st.session_state.tt_live_model_scope = scope
            st.session_state.tt_live_model_consent = False
        blocked = bool(fixture or running or engine_lock or not fingerprint)
        consent = st.checkbox("我明确授权将当前任务与公告发送给本机配置的模型，并承担最多上述次数的调用费用。",
                              key="tt_live_model_consent", disabled=blocked)
        if st.button("授权后启动实时模型跟踪", key="tt_live_model_launch", type="primary", disabled=blocked or not consent):
            # Recheck the scope immediately before launching; authorization is one process only.
            if (consent is True and not blocked and ui.model_config_fingerprint() == fingerprint
                    and not ui.active(st.session_state.get("tt_live_proc"))):
                start(True, max_calls=budget, authorized=True)
            else:
                st.warning("授权或配置已变化，未启动模型。请重新确认。")
        st.caption("预算是该进程的最大模型请求数，达上限后继续公开披露跟踪。未生成概率的任务保持待分析。停止时使用上方「停止本页启动的后台进程」。")
        st.code(f"python live_engine.py --watch --network --execute-llm --max-calls {budget}", language="bash")
        st.caption("上面的命令也是等价的终端入口，但不要与已运行的跟踪进程同时使用。历史五臂受控实验仍需在终端单独确认执行。")

    @st.fragment(run_every=3)
    def refresh():
        state, error = ui.read_live_state(fixture=fixture)
        cols = st.columns([1.25, 1, 1])
        cols[0].metric("中国标准时间 · UTC+8", ui.beijing_clock())
        proc = st.session_state.get("tt_live_proc")
        if proc is not None and proc.poll() is not None and st.session_state.get("tt_proc_was_running"):
            st.session_state.tt_proc_was_running=False
            st.rerun()
        attached = "本页进程运行中" if ui.active(proc) else "本页未启动进程"
        if proc is not None and proc.poll() is not None:
            attached = f"本页进程已退出（{proc.poll()}）"
        if not ui.active(proc) and state and state.get("watcher"):
            attached = "外部持续跟踪记录"
        cols[1].metric("本地跟踪进程", attached)
        if error:
            cols[2].metric("最后检查", "暂无")
            if fixture:
                st.warning("独立测试状态不存在。不会自动用历史数据或真实状态填充。")
            else:
                st.info("还没有持久化实时状态。点击「启动公开披露自动跟踪」或「立即扫描一次公告」进行首次扫描。当前无法判定是否有新公告。")
            return
        timestamp = state.get("updated_at") or state.get("last_checked")
        cols[2].metric("状态更新时间", ui.display_time(timestamp))
        mode = state.get("mode")
        source = state.get("source_status") or state.get("status") or "来源状态未知"
        if fixture or mode == "fixture":
            st.warning("测试夹具 / 演示状态：不是真实公告或真实预测。")
        else:
            if source == "network_poll_completed":
                st.success("已读取实时状态；记录的最新公开披露扫描完成。")
            elif "fail" in str(source) or "partial" in str(source) or "error" in str(source) or "rate_limited" in str(source):
                st.warning(f"最新扫描未完全成功：{source}。不能断言公开信息完整。")
            else:
                st.info(f"已读取本地记录 · 来源状态：{source}。未确认最新网络披露。")
            if mode == "model_enabled":
                st.warning("该状态由显式授权的模型跟踪进程写入。网页自动刷新仅阅读该进程的持久化结果。")
                st.caption(f"该进程剩余模型调用预算：{state.get('remaining_model_calls','尚未上报')}")
            else:
                st.caption("公开数据跟踪模式：不产生新的模型预测。")
        age = ui.age_seconds(timestamp)
        if age is not None:
            if age < -5:
                st.warning("状态时间晚于本机时间，请检查系统时钟或来源时间。")
            elif age > 600:
                st.warning(f"状态已超过 10 分钟（约 {int(age//60)} 分钟前）。这是上次记录，不保证反映当前公开披露。")
        st.caption("后台状态：%s · 心跳：%s · 上次网络检查：%s" % (state.get("status") or "未知",ui.display_time(state.get("heartbeat")),ui.display_time(state.get("last_network_checked"))))
        if state.get("source_status") and state.get("feed_status"):
            with st.expander("公开来源扫描范围与完整性"):
                st.write(state["feed_status"])
        st.markdown("#### 公司动态")
        show_table(state.get("companies"), [
            ("证券代码", "code"), ("公司", "name"), ("最新披露时间", ("latest_disclosure_at", "latest_published_at")),
            ("披露标题", ("latest_disclosure_title", "latest_title")), ("报告期", ("latest_report_period", "report_period")),
            ("状态", "status")], "状态中暂无公司明细。")
        st.markdown("#### 新披露公告")
        announcements = state.get("new_announcements")
        if announcements is None:
            announcements = state.get("observations")
        show_table(announcements, [
            ("证券代码", "code"), ("公告编号", ("ann_id", "announcement_id")), ("标题", ("title", "claim")),
            ("披露时间", ("published_at", "publish_date", "date")), ("观测入库时间", "observed_at"), ("接收类型", "delivery_kind"), ("报告期", "report_period"),
            ("数据来源", "source"), ("PDF来源地址", ("source_url", "url")), ("原文SHA-256", "pdf_sha256")], "本次状态没有新披露项目（不等于从未发布公告）。")
        st.markdown("#### 实时新增任务与待分析判断")
        st.caption(f"本次新增立题 {len(ui.array(state.get('new_tasks')))} 条，持续记录的待分析/待结算 {len(ui.array(state.get('pending_predictions')))} 条。")
        gaps = ui.array(state.get("baseline_gaps"))
        if gaps:
            st.warning(f"本次有 {len(gaps)} 项未取得可核验的同期基准，暂未创建预测。")
            show_table(gaps, [("证券代码", "code"), ("指标", "metric"),
                              ("基准期", "period"), ("目标期", "target"),
                              ("处理建议", "reason")], "暂无缺口。")
        tasks = state.get("pending_predictions")
        if tasks is None:
            tasks = state.get("new_tasks")
        show_table(tasks, [
            ("证券代码", "code"), ("任务", ("claim", "task_id")), ("报告期", "report_period"),
            ("指标", "metric"), ("阈值", "threshold"), ("方向", "comparison"),
            ("模型概率（空值=尚无输出）", "prob"), ("立题时间", ("issued_at", "as_of")),
            ("状态", "status"), ("理由", "reason"), ("证据", "evidence_ids")],
            "尚无任务记录。实时任务不使用历史 V1 判断填充。")
        st.markdown("#### 已结算实时任务")
        show_table(state.get("settled_predictions"), [("任务", ("claim", "task_id")), ("模型概率", "prob"), ("实际值", "actual"), ("真实结果 (0/1)", "outcome"), ("结算时间", "settled_at"), ("状态", "status"), ("结算来源", "settlement")], "当前没有实时任务完成源级结算。条件不足时不会强行生成结论。")
        st.caption("resolved_without_prediction = 真实结果已核对，但此前没有有效模型概率；不计预测命中率或Brier。")
        st.markdown("#### 持久化运行状态")
        show_table(state.get("runs"), [
            ("批次", ("name", "run_name")), ("状态", "status"), ("开始时间", "started_at"),
            ("更新时间", "updated_at"), ("详情", ("detail", "message"))], "没有独立运行记录。")
        errors = ui.array(state.get("errors"))
        if errors:
            with st.expander("跟踪警告 / 错误", expanded=True):
                for item in errors[-20:]:
                    st.text(str(item))
        if (ui.LIVE / "dashboard_tracking.log").exists():
            st.caption("后台技术日志位于 live/dashboard_tracking.log，可在本机排查。")

    refresh()
