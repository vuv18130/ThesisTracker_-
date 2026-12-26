"""Read root evaluator output without importing/recalculating historical engine."""
import streamlit as st
import pandas as pd
import v3_ui_data as ui


def render():
    st.subheader("受控研究 · 已保存评测")
    st.caption("只读取项目根 evaluation/ 的评测产物；不重新查询市场或调用模型。")
    report_baselines, baseline_error = ui.read_json(ui.ROOT / "evaluation" / "v2_baseline" / "baseline_summary.json")
    if not baseline_error:
        with st.expander("V2 确定性基线（不含模型推理）", expanded=False):
            st.caption(str(report_baselines.get("limitations", "")))
            baselines=ui.objects(report_baselines.get("summaries"))
            if baselines:
                kinds=list(dict.fromkeys(x.get("category") for x in baselines))
                kind=st.selectbox("基线任务类型", kinds, key="tt_base_kind")
                horizons=list(dict.fromkeys(x.get("horizon") for x in baselines if x.get("category")==kind))
                when=st.selectbox("基线评分时点", horizons, key="tt_base_when")
                subset=[x for x in baselines if x.get("category")==kind and x.get("horizon")==when]
                st.dataframe(subset, hide_index=True, width="stretch")
    reports = ui.report_catalog()
    if not reports:
        st.info("还没有评测报告。请先在实验管理生成并执行受控实验。")
        return
    report_names=list(reports)
    current=[x for x in report_names if not x.startswith(("legacy_","v1_"))]
    preferred=current[-1] if current else ("legacy_v4_combined" if "legacy_v4_combined" in reports else report_names[0])
    selected = st.selectbox("评测档案", report_names, index=report_names.index(preferred), key="tt_v3_report")
    report, error = ui.read_json(reports[selected])
    if error:
        st.warning(error)
        return
    version = str(report.get("data_version", "未标注"))
    st.write(f"数据与协议版本：{version}")
    if report.get("synthetic_only"):
        st.warning("合成烟雾验证，不是真实模型实验，不纳入实证成绩。")
    elif "legacy" in version or "v1" in selected:
        st.warning("历史 V1 / 离线反事实归档；不是使用 修正后的数据真实重跑的成绩。")
    else:
        st.caption("当前受控评测。模型与派生策略的执行类型以各实验臂元数据为准。")
    st.caption(str(report.get("interpretation", "")))
    rows = []
    for r in ui.objects(report.get("runs")):
        final, first, fund = r.get("final") or {}, r.get("first") or {}, r.get("fund") or {}
        cost = r.get("cost") or {}
        rows.append({"实验名称": r.get("run_name"), "方法": r.get("mode"), "执行类型": r.get("execution_kind"),
                     "最终任务": final.get("n"), "首次 Brier": first.get("brier"), "最终 Brier": final.get("brier"),
                     "财报Brier": fund.get("brier"), "翻转次数": r.get("flips"), "端到端模型调用": cost.get("end_to_end_calls"),
                     "端到端Token": cost.get("end_to_end_tokens"), "证据核验": str(r.get("quote_verified","—"))})
    if rows:
        st.dataframe(rows, width="stretch", hide_index=True)
    if "comparison_fairness" in report:
        with st.expander("对照公平性记录"):
            st.write(report["comparison_fairness"])
    groups = ui.objects(report.get("common_comparisons"))
    if not groups:
        return
    a, b = st.columns(2)
    categories = list(dict.fromkeys(row.get("category") for row in groups))
    category = a.selectbox("任务类型", categories, index=categories.index("fundamental") if "fundamental" in categories else 0, key="tt_v3_category")
    horizons = list(dict.fromkeys(row.get("horizon") for row in groups if row.get("category") == category))
    horizon = b.selectbox("评分时点", horizons, index=horizons.index("issued") if category == "market" and "issued" in horizons else (horizons.index("final") if "final" in horizons else 0),
                         key="tt_v3_horizon")
    group = next((row for row in groups if row.get("category") == category and row.get("horizon") == horizon), None)
    if group:
        st.metric("共同可评分任务", group.get("n_common", 0))
        score_table=ui.score_rows(group)
        plot_rows=[x for x in score_table if x["类型"]=="实验臂" and isinstance(x["Brier"],(float,int))]
        if plot_rows:
            st.caption("Brier 越低越好；只比较图示同一任务与评分时点。")
            st.bar_chart(pd.DataFrame(plot_rows),x="方案",y="Brier",color="类型",horizontal=True)
        st.dataframe(score_table, width="stretch", hide_index=True,
                     column_config={"方向正确率": st.column_config.NumberColumn(format="percent")})
        st.caption(str(group.get("baseline_cutoff_note", "")))
        st.caption("不同提前期、不完整覆盖或不同数据口径不能直接当作策略优劣。")
    st.download_button("下载完整评测 JSON", reports[selected].read_bytes(), file_name=selected.replace("/","_")+"_evaluation.json",
                       mime="application/json", on_click="ignore")
