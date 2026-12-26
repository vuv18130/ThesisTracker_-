"""Read-only research synthesis. No API calls or external imports except the UI."""
import streamlit as st
import pandas as pd
import v3_ui_data as ui

LABELS={'static':'静态','stateless':'独立重估','full':'完整记忆','gated':'证据门控','adaptive':'权重策略'}
NAMES={'002230':'科大讯飞','002371':'北方华创','300308':'中际旭创','601138':'工业富联','688008':'澜起科技','688041':'海光信息','688256':'寒武纪','688981':'中芯国际'}
def table(group):
    return pd.DataFrame([{'策略':LABELS[a],'任务数':v['n'],'Brier':round(v['brier'],4),'准确率':v['accuracy'],'平均提前天数':round(v['mean_lead_days'],1)}
                         for a,v in group['scores'].items() if v])

def render():
    st.header("研究成果")
    result,err=ui.read_json(ui.ROOT/'evaluation'/'research_insights.json')
    if err:
        st.error("研究成果文件缺失，请在项目根目录运行 python analyze_frozen.py（仅复算本地数据）。")
        return
    cohort=st.radio("实验档案",list(result['cohorts']),horizontal=True,key='insight_cohort')
    c=result['cohorts'][cohort]
    st.caption("历史全量评测与V4受控试跑独立展示；共同任务指各组都具备有效预测的同一任务。0.5归为正类。")
    g=c['groups']['共同任务']; stat=g['scores']['static']['brier']; dyn=g['scores']['stateless']['brier']
    a,b,d,e=st.columns(4);a.metric("全部结算任务",c['n_settled']);b.metric("五组共同任务",g['n']);d.metric("独立重估 Brier",f"{dyn:.4f}");e.metric("相对静态误差下降",f"{(1-dyn/stat):.1%}")
    if cohort=='历史全量':
        st.info("独立重估在8家公司均改善静态概率误差；完整记忆减少翻转但总体误差较高。市场发行预测与财务预测应分开衡量。")
        st.caption("历史权重策略为组员线性权重后处理；V4为正式披露自适应权重，参数口径不同。历史三组提示、数据权限和初始判断不完全一致。")
    else:
        st.info("寒武纪同一初始判断、同一数据协议；动态策略共同改善静态概率误差。")
    tabs=st.tabs(["策略表现","公司与财务指标","预测期限","稳定性与概率校准","典型案例"])
    with tabs[0]:
        opts=[x for x in c['groups'] if x!='动态市场最终（历史仅描述）']
        key=st.selectbox("任务范围",opts,key='insight_group')
        t=table(c['groups'][key])
        st.bar_chart(t,x='策略',y='Brier',horizontal=True)
        st.dataframe(t,hide_index=True,width="stretch",column_config={'准确率':st.column_config.NumberColumn(format='percent')})
        if key.startswith('市场'):
            st.caption("市场使用发行时概率；中性0.5概率的Brier为0.25。")
    with tabs[1]:
        for title,mapping in [('公司',c['companies']),('财务指标',c['financial_metrics'])]:
            st.subheader(title)
            rows=[{'范围':NAMES.get(k,{'REV':'营收增速','GM':'毛利率','NP':'净利润增速'}.get(k,k)),'共同任务':v['n'],**{LABELS[a]:round(m['brier'],4) for a,m in v['scores'].items() if m}} for k,v in mapping.items()]
            df=pd.DataFrame(rows);st.dataframe(df,hide_index=True,width='stretch')
            st.bar_chart(df.set_index('范围').drop(columns='共同任务'))
    with tabs[2]:
        st.caption("只比较达到对应提前天数时已有的财务预测，实际提前期见原评分存档。")
        df=pd.DataFrame([{'时点':k,**{LABELS[a]:m['brier'] for a,m in v['scores'].items() if m}} for k,v in c['lead'].items()]).set_index('时点')
        st.caption('阶段顺序：首次、90日、60日、30日、20日、7日、最终。')
        st.line_chart(df.reset_index(drop=True))
        st.dataframe(df.round(4),width="stretch")
    with tabs[3]:
        rows=[{'策略':LABELS[a],'更新机会':v['n_updates'],'非零更新':v['n_nonzero'],'方向正确率':v['direction_accuracy'],'翻转':v['flips'],'执行类型':v['execution_kind']} for a,v in c['updates'].items()]
        st.dataframe(rows,hide_index=True,width='stretch',column_config={'方向正确率':st.column_config.NumberColumn(format='percent')})
        selected=st.selectbox("财务概率校准策略",list(LABELS),format_func=LABELS.get,key='insight_cal')
        # Bins are descriptive; counts are shown instead of unsupported precision.
        st.dataframe(c['calibration'][selected],width='stretch',hide_index=True)
    with tabs[4]:
        entries=c['cases']
        sample=st.selectbox("按独立重估Brier改善排序",range(len(entries)),format_func=lambda i:f"{NAMES.get(entries[i]['code'],entries[i]['code'])} · {entries[i]['task_id'].split('-')[-2:]} · {entries[i]['gain']:+.3f}",key='insight_case')
        case=entries[sample]; a,b,d=st.columns(3)
        a.metric("首次概率",f"{case['first']:.0%}");b.metric("最终概率",f"{case['final']:.0%}");d.metric("结果","成立" if case['outcome'] else "不成立")
        st.caption(f"首次 {case['first_asof']} → 最终 {case['final_asof']} → 结算 {case['resolve']}")
        st.bar_chart(pd.DataFrame([{'策略':LABELS[a],'概率':v} for a,v in case['probabilities'].items()]),x='策略',y='概率',horizontal=True)
        st.write("命题 ID：",case['task_id'])
        if cohort=='V4受控试跑':
            mode=st.selectbox("原始模型推理与引用",['static','stateless','full'],format_func=LABELS.get,key='insight_case_arm')
            raw,err=ui.read_json(ui.ROOT/'runs'/f'v4-bailian-pilot01-r01-{mode}'/case['code']/'result.json')
            if not err:
                for h in raw.get('history',[]):
                    if h['task_id']==case['task_id']:
                        with st.expander(f"{h['as_of']} · {h['prob']:.0%}"):
                            st.write(h.get('reason',''))
                            for eid in h.get('evidence',[]):
                                ev=raw.get('cited_evidence',{}).get(eid,{})
                                st.caption(f"{ev.get('title','')} · 第 {ev.get('page','?')} 页")
                                st.text(ev.get('text',''))
            else:
                st.info("公开协作版不附完整模型请求与原始试跑档案；可下载课程案例，或取得组内完整归档后复核。")
        else:
            st.caption("历史推理和原始公告可在「历史验证」「原文证据核查」中查看。")
        demo=ui.ROOT/"ThesisTracker_寒武纪离线证据回放.html"
        if demo.is_file():
            st.download_button("下载寒武纪离线证据回放",demo.read_bytes(),demo.name,"text/html",on_click="ignore")
    st.download_button("下载当前研究统计 JSON",(ui.ROOT/'evaluation'/'research_insights.json').read_bytes(),file_name='research_insights.json',mime='application/json',on_click='ignore')
