"""Integrated, read-only provenance and explicitly launched research features."""
from pathlib import Path
import streamlit as st
import pandas as pd
import pymupdf
import config as C
import v3_ui_data as ui
import controlled_manager
import live_page


def evidence_panel(code):
    st.subheader("原文证据与时点核查")
    audit, error = ui.read_json(ui.ROOT / "evaluation" / "evidence_audit_v1.json")
    manifest, err2 = ui.read_json(ui.ROOT / "data" / "manifest_v2.json")
    if error or err2:
        st.error("证据档案或数据版本描述缺失。不会以历史评分填充。")
        return
    top = st.columns(4)
    top[0].metric("共享原始 PDF", len(list(C.PDF.glob("*.pdf"))))
    top[1].metric("原文定位通过", f"{audit['by_status'].get('verified', 0)}/{audit['total']}")
    top[2].metric("首发财报核验字段", manifest.get("verified_numeric_fields"))
    top[3].metric("披露日期修正", manifest.get("corrected_date_rows"))
    st.caption("定位通过只证明引用可回查；不证明推理、情绪或预测正确。人工语义盲审尚待完成。")
    with st.expander("首发财报字段核验（原值、复算、页码）"):
        metrics=pd.read_csv(ui.ROOT/"data"/"verified_metrics.csv",dtype={"code":str,"ann_id":str,"period":str})
        sub=metrics[metrics["code"]==code][["period","metric","verified_value","vendor_value","difference","page","formula","ann_id"]]
        st.dataframe(sub,hide_index=True,width="stretch")
    rows = [x for x in ui.objects(audit.get("rows")) if str(x.get("company_code")) == code]
    if not rows:
        st.info("所选公司暂无历史引用条目。")
        return
    choices = list(range(len(rows)))
    idx = st.selectbox("原始引用记录", choices, format_func=lambda i: f"{rows[i].get('run')} · {rows[i].get('announcement_id')} · 第 {rows[i].get('page')} 页 · {rows[i].get('status')}", key="v4_evidence_row_"+code)
    item = rows[idx]
    rid = str(item.get("announcement_id", ""))
    st.json({k:v for k,v in item.items() if k != "raw_text"}, expanded=False)
    if rid.isdigit() and (C.PDF / (rid+".pdf")).is_file():
        p = C.PDF / (rid+".pdf")
        page=int(item.get("page") or 0)
        with st.expander("查看原件所在页", expanded=False):
            with pymupdf.open(p) as doc:
                if 1<=page<=len(doc):
                    st.image(doc[page-1].get_pixmap(matrix=pymupdf.Matrix(1.3,1.3)).tobytes("png"),caption=f"公告 {rid} · 第 {page} 页",width="stretch")
                else:
                    st.warning("该引用页码无法定位。")
        st.download_button("下载该公告原件", p.read_bytes(), file_name=p.name, mime="application/pdf", on_click="ignore")
    else:
        st.warning("本地未安装公告原件。可使用完整组内证据包，或按 README 从公开来源补齐，不自动下载。")
    sample = ui.ROOT / "docs" / "evidence_review"
    for f in sorted(sample.glob("*.csv")):
        if "key" not in f.name and "sampling" not in f.name and "answer" not in f.name:
            st.download_button("下载盲审表 · " + f.name, f.read_bytes(), f.name, "text/csv", on_click="ignore")


def render(entries=None):
    st.subheader("受控研究与证据驱动跟踪")
    st.caption("与同一工作台的历史回放及统计预测共享原始公告，但新实验、历史回放、统计基线与真实模型前瞻各自保留独立数据协议和账本。")
    code = st.selectbox("研究公司", list(C.UNIVERSE), format_func=lambda c: C.UNIVERSE[c]["name"]+" · "+c,
                        index=list(C.UNIVERSE).index(st.session_state.get("watch_code", "688256")) if st.session_state.get("watch_code", "688256") in C.UNIVERSE else 0,
                        key="v4_research_company")
    mode = st.segmented_control("研究模块", ["五臂实验与结果", "原文证据核查", "证据驱动跟踪"], default="五臂实验与结果",
                                required=True, key="v4_research_section")
    if mode == "五臂实验与结果":
        controlled_manager.render(entries)
    elif mode == "原文证据核查":
        evidence_panel(code)
    else:
        st.info("本页为独立的 V3/V4 公开披露与模型预测账本；不把工作台的 128 个统计基线命题改写为模型预测。")
        live_page.render()
