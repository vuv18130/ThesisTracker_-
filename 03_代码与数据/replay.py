"""Point-in-time playback. The selected task is the shared context for every panel."""
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config as C
import dashboard_data as data
import evaluate
import navigation
from research import aligned as peers
from views import (COLORS, FILTERS, MODES, answer, delta, direction, financial_check, matches, pct,
                   review, snapshot, status)


def select_value(key, options, default):
    if st.session_state.get(key) not in options:
        remembered = st.session_state.get('saved_' + key)
        st.session_state[key] = remembered if remembered in options else default


def remember(*keys):
    for key in keys:
        st.session_state['saved_' + key] = st.session_state[key]


def move(key, value):
    st.session_state[key] = value


def timeline(stream, dates, day):
    index = dates.index(day)
    events = {event['date']: event['docs'] for event in stream['events']}
    titles = '、'.join(doc['title'] for doc in events.get(day, []))
    label = titles or ('初始判断' if not index else '回放结束 · 最终结果' if day == C.RESOLVE_END else '对话所选日期')
    with st.container(key='panel_timeline'):
        text, previous, following = st.columns([12, 1, 1], gap='small', vertical_alignment='center')
        text.html(f'<div class="tt-row"><div><span class="tt-date">回放日期 {day}</span> '
                  f'<span class="tt-over">{escape(label)}</span></div>'
                  f'<span class="tt-note">节点 {index+1} / {len(dates)}</span></div>')
        previous.button('上一节点', icon=':material/chevron_left:', disabled=not index,
                        key='prev', on_click=move, args=('day', dates[max(index-1, 0)]), width='stretch')
        following.button('下一节点', icon=':material/chevron_right:', disabled=index == len(dates)-1,
                         key='next', on_click=move, args=('day', dates[min(index+1, len(dates)-1)]), width='stretch')
        st.select_slider('披露时间轴', dates, key='day', label_visibility='collapsed')


def trajectory(cards, mode, stream, day):
    heading, option = st.columns([3, 1.25], vertical_alignment='center')
    heading.html('<div class="tt-h" id="tt-main-chart" role="heading" aria-level="2" '
                 'aria-describedby="tt-chart-task" tabindex="-1">概率轨迹</div>')
    simulation = False
    if 'adaptive' in cards and mode != 'adaptive':
        simulation = option.toggle('自适应模拟', key='simulation', help='在历史独立重估上叠加规则权重，不调用模型。')
    fig = go.Figure()
    docs = {event['date']: '、'.join(doc['category'] for doc in event['docs']) for event in stream['events']}
    last = cards[mode]['outcome']
    stop = last['resolve_date'] if last else day
    used = [key for key in MODES if key in cards and (key != 'adaptive' or simulation or mode == key)]
    dates = sorted({row['as_of'] for key in used for row in cards[key]['seq']})
    legend = []
    for key in used:
        rows = cards[key]['seq']
        probs = [row['prob'] for row in rows]
        days = [row['as_of'] for row in rows]
        if key == 'static' and len(dates) > 1:
            days, probs = dates, [probs[0]] * len(dates)
        legend.append(f'<span><i style="border-color:{COLORS[key]}"></i>{MODES[key]} <b>{pct(probs[-1])}</b></span>')
        fig.add_trace(go.Scatter(x=days, y=probs, name=MODES[key],
            mode='lines' if key == 'static' and len(days) > 1 else 'lines+markers',
            marker=dict(size=8, color=COLORS[key], line=dict(color='white', width=1.4)),
            line=dict(color=COLORS[key], width=3 if key == mode else 2.1,
                      dash={'static':'dash','adaptive':'dot'}.get(key,'solid')),
            customdata=[docs.get(date, '初始判断') for date in days],
            hovertemplate='%{customdata} · '+ MODES[key] +' %{y:.2%}<extra></extra>'))
    st.html(f'<div id="tt-chart-task" class="tt-chart-claim">{escape(cards[mode]["claim"])}</div>'
            '<div class="tt-legend">'+''.join(legend)+'</div>')
    fig.add_hline(y=.5, line_width=1, line_dash='dot', line_color='#9eadbb')
    fig.update_layout(height=231, showlegend=False, hovermode='x unified',
        margin=dict(l=47,r=15,t=10,b=34), font=dict(size=12,color='#536e84'),
        paper_bgcolor='white', plot_bgcolor='white', hoverlabel=dict(bgcolor='white'),
        xaxis=dict(type='category', categoryorder='array', categoryarray=dates, tickvals=dates,
                   ticktext=[date[5:].replace('-','/') for date in dates], fixedrange=True,
                   showgrid=True, gridcolor='#f0f3f6', autotickangles=[0,-45,-90],
                   ticklabelstandoff=6, automargin=True),
        yaxis=dict(range=[-.03,1.03], tickformat='.0%', dtick=.25, fixedrange=True,
                   gridcolor='#e6edf1', zeroline=False, ticklabelstandoff=6, automargin=True))
    st.plotly_chart(fig, theme=None, config={'displayModeBar':False}, width='stretch',
                    alt='截至 '+stop+'，各模式在披露节点的预测概率')
    st.caption('横轴按披露节点等距排列 · 50% 为方向分界' if len(dates)>1 else '该任务目前只有一次判断。')
    if 'adaptive' in used:
        st.caption('紫色点线为离线模拟：正式财报权重 80%，业绩预告及快报 60%，首次判断 100%。')


@st.dialog('公告证据', width='large')
def evidence_dialog(result, rows):
    choices = list(reversed(rows))
    row = st.selectbox('判断日期', choices, format_func=lambda item: item['as_of']+' · '+pct(item['prob']))
    st.write(row['reason'])
    bank = result['cited_evidence']
    options = [ref for ref in row['evidence'] if ref in bank and bank[ref]['publish_date'] <= row['as_of']]
    if not options:
        st.warning('这次判断没有可用的历史证据。')
        return
    ref = st.selectbox('引用片段', options, format_func=lambda key:
                       f"{bank[key]['title']} · 第 {bank[key]['page']} 页 · 片段 {bank[key]['start']}")
    source = bank[ref]
    path = C.PDF / (source['ann_id']+'.pdf')
    version = data.stamp(path)
    state = data.verify(source, version)
    st.caption(f"披露于 {source['publish_date']}　·　{ref}")
    if state == 'verified':
        st.success('原页文字匹配通过。此项只核对引用文字，不验证预测推理。')
    elif state == 'missing':
        st.warning('缺少原文，当前仅显示存档片段。运行 prepare_pdfs.py 后可重新核验。')
    else:
        st.warning('核验结果：'+evaluate.LABELS[state])
    preview = False
    if version and state != 'unreadable':
        with st.container(horizontal=True, vertical_alignment='center'):
            preview = st.toggle('查看 PDF 原页', key='pdf_'+ref)
            st.download_button('下载公告 PDF', path.read_bytes(), path.name, 'application/pdf', on_click='ignore')
    if preview:
        try:
            st.image(data.page_image(source['ann_id'], int(source['page']), version), width='stretch')
            return
        except (IndexError, ValueError, RuntimeError, OSError):
            st.warning('无法预览该页，请下载原文检查。')
    with st.container(height=360):
        st.text(source['text'])


def thesis(result, card, check):
    row = card['h']
    prior = f'<span class="tt-prior">{pct(row["prev_prob"])} →</span>' if row['prev_prob'] is not None else ''
    state_class = {None:'tt-wait', True:'tt-good', False:'tt-bad'}[card['hit']]
    badge = 'tt-good' if delta(row)>0 else 'tt-bad' if delta(row)<0 else ''
    evidence = result['cited_evidence'][row['evidence'][0]]
    st.html(f'<div class="tt-row"><div class="tt-h">当前判断</div>'
            f'<span class="tt-label {state_class}">{status(card)}</span></div>'
            f'<div class="tt-mobile-claim">{escape(card["claim"])}</div>'
            f'<div class="tt-delta">{prior}<span class="tt-big">{pct(row["prob"])}</span>'
            f'<span class="tt-label {badge}">{direction(row)}</span></div>'
            f'<div class="tt-note">{row["as_of"]} · {"独立重估原文" if result.get("simulation") else "模型原文"}</div>'
            f'<div class="tt-copy">{escape(row["reason"])}</div>')
    if check and check['notice']:
        st.html(f'<div class="tt-box tt-check">{escape(check["notice"])}</div>')
    if result.get('simulation'):
        st.caption(f"离线模拟 · 独立重估 {pct(row['independent_prob'])}，本次权重 {pct(row['alpha'])}。")
    if card['outcome']:
        actual = card['outcome']
        unit = '%' if card['category']=='fundamental' else ' 个百分点'
        st.html(f'<div class="tt-box">{actual["resolve_date"]} 验证 · 命题{"成立" if actual["outcome"] else "不成立"} · 实际 {actual["actual"]:.2f}{unit}</div>')
    st.html(f'<div class="tt-box">《{escape(evidence["title"])}》第 {evidence["page"]} 页 · 共 {len(row["evidence"])} 条引用</div>')
    if st.button('查看证据与原文', key='evidence', icon=':material/description:', width='stretch'):
        evidence_dialog(result, card['seq'])


def questions(cards, tid, other, bank, context, check):
    st.caption('本地关键词查询，不调用模型。财报按判断日核对；最大变动和最近误判在当前公司已显示的任务中查找。')
    question = None
    comparison = ['与'+MODES[other['mode']]+'对比'] if other else []
    with st.container(horizontal=True, gap='small'):
        for example in ['为什么调整？','核对财报数字','哪次变动最大？',*comparison,'最近一次误判','复盘当前判断']:
            if st.button(example, key='ask_'+example):
                question = example
    with st.form('query', clear_on_submit=True, border=False):
        field, submit = st.columns([8,1],vertical_alignment='center')
        typed = field.text_input('查询记录', placeholder='例如：这次上调引用了哪份公告？', label_visibility='collapsed')
        if submit.form_submit_button('查询', type='primary', width='stretch') and typed.strip():
            question = typed
    if question:
        st.session_state.last_query = (context, question)
    previous, saved = st.session_state.get('last_query', (None, None))
    if previous == context:
        text = answer(saved, cards, tid, other, bank, check)
        st.html(f'<div class="tt-box"><b>{escape(saved)}</b><div class="tt-copy">{escape(text)}</div></div>')


def detail(cards, result, tid, other, context, check):
    card = cards[tid]
    with st.container(key='panel_detail'):
        panel = st.segmented_control('详情', ['记录问答','观点历史','自动复盘'], default='记录问答',
                                     required=True, key='details', label_visibility='collapsed')
        if panel == '记录问答':
            questions(cards, tid, other, result['cited_evidence'], context, check)
        if panel == '观点历史':
            for row in reversed(card['seq']):
                st.html(f'<div class="tt-over">{row["as_of"]}　{pct(row["prob"])}　{direction(row)}</div>'
                        f'<div class="tt-copy">{escape(row["reason"])}</div>')
        if panel == '自动复盘':
            st.write(review(card))
            st.caption('方向以预测概率是否达到 50% 判断；命题不成立不等于预测错误。复盘基于记录，不推测因果。')


def scroll_to_chart():
    # A fresh script identity makes consecutive clicks on the same task work.
    sequence = st.session_state.get('chart_jump_sequence', 0) + 1
    st.session_state.chart_jump_sequence = sequence
    st.html(f'<script data-jump="{sequence}">' + """
        requestAnimationFrame(() => {
            const heading = document.getElementById('tt-main-chart');
            if (!heading) return;
            const panel = heading.closest('.st-key-panel_chart') || heading;
            const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
            heading.focus({preventScroll: true});
            panel.scrollIntoView({block: 'start', behavior: reduced ? 'instant' : 'smooth'});
        });
    </script>""", unsafe_allow_javascript=True)


def overview(cards, day, code):
    with st.container(key='panel_list'):
        changed = sum(card['changed'] for card in cards.values())
        settled = sum(card['hit'] is not None for card in cards.values())
        st.html(f'<div class="tt-row"><div class="tt-h">全部任务 · {len(cards)}</div>'
                f'<div class="tt-note">本次调整 {changed}　已有结果 {settled}　等待结果 {len(cards)-settled}</div></div>')
        choice = st.segmented_control('筛选观点', FILTERS, default=FILTERS[0], required=True,
                                      label_visibility='collapsed', key='filter', help='本次变化含新建任务；重点变化为本次调整至少 10 个百分点。')
        visible = [card for card in cards.values() if matches(card, choice)]
        if not visible:
            st.info('当前日期没有符合筛选条件的任务，请切换筛选或时间节点。')
            return
        rows = []
        for card in sorted(visible, key=lambda item: (item['changed'], item['h']['as_of'], abs(delta(item['h']))), reverse=True):
            row = card['h']
            label = f"{pct(row['prob'])}　{card['claim']}　·　{status(card)}"
            current = card['tid'] == st.session_state.task
            with st.expander(label):
                st.caption(('当前主图 · ' if current else '') + f"{row['as_of']} · {direction(row)}")
                st.write(row['reason'])
                if card['outcome']:
                    st.write(review(card))
                if st.button('返回主图' if current else '在主图中查看', icon=':material/arrow_upward:',
                             on_click=move, args=('task', card['tid']), key='show_'+card['tid']):
                    scroll_to_chart()
            rows.append({'任务':card['claim'], '判断日期':row['as_of'], '预测概率':row['prob'],
                         '较上次':direction(row), '方向':status(card), '理由':row['reason'],
                         '证据编号':' | '.join(row['evidence'])})
        st.download_button('导出筛选结果', pd.DataFrame(rows).to_csv(index=False).encode('utf-8-sig'),
                           f'{code}_{day}.csv', 'text/csv', icon=':material/download:', on_click='ignore')


def render(entries):
    with st.container(key='panel_filters'):
        company, batch, task = st.columns([1, 1.25, 2.2])
        select_value('run', entries, next(iter(entries)))
        name = batch.selectbox('预测模式', list(entries), key='run',
                               format_func=lambda key: MODES[entries[key]['mode']]+' · '+key)
        codes = entries[name]['codes']
        select_value('company', codes, '688256' if '688256' in codes else codes[0])
        code = company.selectbox('跟踪公司', codes, key='company',
                                 format_func=lambda key: C.UNIVERSE[key]['name']+' · '+key)
        result = data.stock(name, code)
        stream = data.read(C.event_dir(legacy=not result.get('dataset')) / f'{code}.json')
        dates = sorted({stream['baseline_date'], C.RESOLVE_END, *(event['date'] for event in stream['events'])})
        if st.session_state.get('saved_company') == code and st.session_state.get('saved_run') == name:
            selected_day = st.session_state.get('saved_day')
            if selected_day and C.START <= selected_day <= C.RESOLVE_END and selected_day not in dates:
                dates = sorted([*dates, selected_day])
        select_value('day', dates, '2026-08-08' if '2026-08-08' in dates else dates[max(0, len(dates)-3)])
        day = st.session_state.day
        cards = snapshot(result, data.outcomes(name, code), day)
        if not cards:
            st.info('此日期暂无判断。')
            timeline(stream, dates, day)
            return
        target = f'{code}-F-20260930-REV'
        select_value('task', cards, target if target in cards else next(iter(cards)))
        tid = task.selectbox('预测任务', list(cards), key='task', format_func=lambda key: cards[key]['claim'])
    timeline(stream, dates, day)
    remember('run','company','day','task')
    with st.container(horizontal=True, vertical_alignment='center'):
        st.button('继续投研对话', key='replay_chat', icon=':material/forum:', on_click=navigation.chat,
                  args=(name, code, day, tid))
        if day != dates[-1]:
            st.button('查看最终结果', key='replay_end', icon=':material/last_page:', on_click=move, args=('day', dates[-1]))
        st.caption('回放只展示所选日期已知的信息，不是今天的实盘。')
    card = cards[tid]
    current_path = C.EVENTS / f'{code}.json'
    check = financial_check(data.read(current_path), card) if current_path.is_file() else None
    aligned = peers(entries, name, code, card, tid, day)
    left, right = st.columns([1.7,1], gap='medium')
    with left.container(key='panel_chart', height='stretch'):
        trajectory(aligned, result['mode'], stream, day)
    with right.container(key='panel_thesis', height='stretch'):
        thesis(result, card, check)
    other = aligned.get('full' if result['mode']=='stateless' else 'stateless')
    detail(cards, result, tid, other, (name, code, day, tid), check)
    overview(cards, day, code)
    with st.expander('实验信息与数据口径'):
        version = '首次披露快照' if result.get('dataset') else '原始历史批次，未用修正后的数据重新推理'
        st.write(f"{version} · 模型 {result['model']} · 脱敏：{'是' if result['anonymize'] else '否'}")
        st.caption(f"全程 {result['usage']['calls']} 次模型调用 · {result['elapsed_sec']} 秒。回放、原文核验与记录问答不调用模型。")
