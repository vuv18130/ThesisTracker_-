"""Side-by-side scores with explicit sample and observation-time controls."""
from html import escape
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config as C
import dashboard_data as data
from views import MODES, COLORS, pct


def fmt(value, percent=False):
    if value is None:
        return '—'
    return pct(value) if percent else f'{value:.4f}'


def label(report):
    name = report['run_name']
    return MODES[report['mode']] if name in ('pro-full','pro-stateless','pro-static','sim-adaptive') else name


def metrics(report, field):
    score = report[field]
    items = [
        ('预测准确率',fmt(score['acc'], True),f"{score['n']} 个任务"),
        ('Brier 分数',fmt(score['brier']),'越低越好'),
        ('方向翻转',str(report['flips'])+' 次','全程跨越 50% 分界'),
        ('更新方向正确率',fmt(report['update_dir_acc'],True),f"全程 {report['n_nonzero_updates']} 次有效更新"),
    ]
    blocks = ''.join(f'<div class="tt-stat"><div class="tt-note">{title}</div><b>{value}</b>'
                     f'<div class="tt-note">{note}</div></div>' for title, value, note in items)
    st.html(f'<div class="tt-stats">{blocks}</div>')


def render(entries):
    st.html('<div class="tt-row"><div class="tt-h">实验对比</div><div class="tt-note">历史全周期评测 · 不受回放日期限制</div></div>')
    with st.container(key='panel_options'):
        versions = list(dict.fromkeys(meta.get('dataset','legacy') for meta in entries.values()))
        dataset = versions[0]
        if len(versions)>1:
            dataset = st.radio('数据版本',versions,horizontal=True,
                               format_func=lambda key:'原始历史批次' if key=='legacy' else '首次披露快照')
        options = [name for name, meta in entries.items() if meta.get('dataset','legacy') == dataset]
        names = st.multiselect('对比批次', options, default=options[:4], key='batches_'+dataset,
                               format_func=lambda key:MODES[entries[key]['mode']]+' · '+key)
        if not names:
            st.info('请选择至少一个批次。')
            return
        sample, category, time, focus = st.columns([1.15,1.05,1.15,1.15])
        shared = sample.selectbox('样本口径',['共同任务','各批次全量'],key='sample') == '共同任务'
        categories = {'全部任务': None,'财报指标':'fundamental','20 日超额收益':'market'}
        kind = category.selectbox('任务类型', list(categories), key='kind')
        field = 'final' if time.selectbox('评分时点',['最终更新','首次预测'], key='score_time')=='最终更新' else 'first'
        chosen = focus.selectbox('指标卡批次', names,key='focus',format_func=lambda key:MODES[entries[key]['mode']]+' · '+key)
    with st.spinner('正在汇总预测和核验原文…'):
        reports = data.reports(names, categories[kind], shared)
    if not any(item[field]['n'] for item in reports):
        st.info('所选批次没有对应的可结算任务，请调整筛选条件。')
        return
    metrics(next(item for item in reports if item['run_name']==chosen),field)
    if not shared and len({item[field]['n'] for item in reports})>1:
        st.warning('各批次覆盖任务不同，不宜直接排名。选择「共同任务」可对齐样本。')
    with st.container(key='panel_comparison'):
        title = '最终更新' if field=='final' else '首次预测'
        scope = '共同任务' if shared else '各批次全量'
        st.html(f'<div class="tt-row"><div class="tt-h">Brier 分数 · {title}</div><span class="tt-note">{scope} / {kind}</span></div>')
        chart = go.Figure()
        rows = []
        for item in reports:
            selected = item[field]
            mode = item['mode']
            if selected['n']:
                chart.add_trace(go.Bar(y=[escape(label(item))], x=[selected['brier']], orientation='h',
                    marker_color=COLORS[mode], text=[fmt(selected['brier'])], textposition='outside',
                    hovertemplate='%{y} · Brier %{x:.4f}<extra></extra>',width=.50))
            rows.append({'批次':item['run_name'], '模式':MODES[mode], '任务数':selected['n'], '首次 Brier':item['first']['brier'],
                '最终 Brier':item['final']['brier'], title+'准确率':fmt(selected['acc'],True),
                '翻转次数':item['flips'], '平均变动':fmt(item['mean_abs_shift'],True),
                '更新方向正确率':fmt(item['update_dir_acc'],True), '全批次引用':item['quote_verified']})
        high = max(item[field]['brier'] or 0 for item in reports)
        chart.update_layout(height=65+len(reports)*45,margin=dict(l=83,r=47,t=4,b=30),showlegend=False,
            xaxis=dict(range=[0,max(high*1.06,.01)],showgrid=True,gridcolor='#edf1f5',fixedrange=True),
            yaxis=dict(autorange='reversed',fixedrange=True,automargin=True,ticklabelstandoff=6),
            font=dict(color='#516981'),plot_bgcolor='white')
        chart.update_traces(cliponaxis=False)
        st.plotly_chart(chart,config={'displayModeBar':False},theme=None,width='stretch')
        frame = pd.DataFrame(rows)
        st.dataframe(frame,hide_index=True,width='stretch',column_config={key:st.column_config.NumberColumn(format='%.4f') for key in ['首次 Brier','最终 Brier']})
        st.download_button('导出对比表',frame.to_csv(index=False).encode('utf-8-sig'),f'scores_{field}.csv',
                           mime='text/csv',icon=':material/download:',on_click='ignore')
    if any(item['mode']=='adaptive' for item in reports):
        st.caption('自适应模拟来自独立重估记录，使用固定权重，不是新模型推理。模拟复用原引用，不重复计算独立证据数量。')
    if dataset=='legacy':
        st.caption('历史模型使用旧数据输入。本页复算其原始预测，不代表使用首次披露快照重跑的表现。')
        template = C.RUNS / 'figures/review_template.csv'
        if template.exists() and {'pro-stateless','pro-full'}.issubset(names):
            with st.expander('人工核查 · 20 条配对更新'):
                st.write('固定抽样：8 家公司各一组财报更新，另取两组行情更新。每组对照同一天、同一命题的两种模型回答，不随上方筛选改变。')
                st.caption('表中不含事后结果。请对照 data/pdf 中的公告页，记录引用是否支持原文、数字口径和推理是否正确。')
                st.download_button('下载待核查表', template.read_bytes(), 'review_template.csv', 'text/csv', on_click='ignore')
    with st.expander('指标与核验说明'):
        st.write('共同任务：按任务编号、阈值、基准、起止时间及结算结果取交集。若只选择一个批次，则使用其全部可结算任务。')
        st.write('Brier 是预测概率与实际结果（0 或 1）之差的平方均值。首次预测用于衡量起点判断，最终更新用于衡量持续跟踪。')
        st.write('翻转和方向正确率是全程统计。概率差按四位小数计算，变化达到 1 个百分点才计入有效更新。未更新的方向正确率显示为 —。')
        st.write('引用核验覆盖整个批次，与任务筛选无关。通过代表原页包含引用文字，不等于推理成立。')
