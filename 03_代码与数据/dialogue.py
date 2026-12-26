"""Local dialogue UI. All model traffic is behind one explicit per-answer button."""
from html import escape
import os

import streamlit as st
from dotenv import dotenv_values

import config as C
import dashboard_data as data
import navigation
import research as r
from replay import evidence_dialog
from views import MODES, direction, pct, status


def queue(question=None):
    text = question if question is not None else st.session_state.question
    if text and text.strip():
        st.session_state.pending_question = text.strip()


def select(key):
    r.change(st.session_state.research, **{key: st.session_state['chat_'+key]})


def clear():
    st.session_state.research.update(turns=[], bet=None)


def filters(ctx, codes, cards, dates):
    # The permanent context is distinct from widget state (which Streamlit discards on navigation).
    labels = dict(code='研究公司', day='回放日期', tid='研究命题')
    choices = dict(code=codes, day=dates, tid=list(cards))
    formats = dict(code=lambda code: r.company(code)+' · '+code,
                   day=lambda day: day+(' · 终点' if day == C.RESOLVE_END else ''),
                   tid=lambda tid: cards[tid]['claim'])
    with st.container(key='panel_filters'):
        columns = st.columns([1.1,1,2.05])
        for col, key in zip(columns, labels):
            widget = 'chat_'+key
            if st.session_state.get(widget) != ctx[key]:
                st.session_state[widget] = ctx[key]
            col.selectbox(labels[key], choices[key], format_func=formats[key], key=widget,
                          on_change=select, args=(key,))


def sidebar(ctx, card, dates, result):
    day, h = ctx['day'], card['h']
    is_last = day == dates[-1]
    state = {None:'tt-wait', True:'tt-good', False:'tt-bad'}[card['hit']]
    with st.container(key='panel_context'):
        st.html(f'<div class="tt-row"><div class="tt-h">{r.company(ctx["code"])}</div>'
                f'<span class="tt-label {state}">{status(card)}</span></div>'
                f'<div class="tt-focus-text">{escape(card["claim"])}</div>'
                f'<div class="tt-judgment"><b>{pct(h["prob"])}</b><span class="tt-over">{direction(h)}</span></div>'
                f'<div class="tt-note">{h["as_of"]} 判断 · {MODES[card["mode"]]}</div>')
        if card['outcome']:
            item = card['outcome']
            unit = '%' if card['category'] == 'fundamental' else ' 个百分点'
            st.html(f'<div class="tt-box">{item["resolve_date"]} 验证 · 实际 {item["actual"]:.2f}{unit}</div>')
        if ctx['bet']:
            st.caption(f"我的判断：{pct(ctx['bet']['prob'])} · {ctx['bet']['day']}")
        if st.button('查看判断原文', key='chat_evidence', icon=':material/description:', width='stretch'):
            evidence_dialog(result, card['seq'])
        st.button('在主图中查看', key='chat_replay', icon=':material/timeline:', width='stretch',
                  on_click=navigation.replay, args=(ctx['name'],ctx['code'],day,ctx['tid']))
        st.html(f'<div class="tt-line"></div><div class="tt-row"><b>回放进度</b><span class="tt-over">{day}</span></div>')
        if not is_last:
            if any(day < d < dates[-1] for d in dates):
                st.button('下一次披露', key='chat_next', type='primary', icon=':material/skip_next:',
                          width='stretch', on_click=queue, args=('下一次披露',))
            st.button('查看最终结果', key='chat_final', icon=':material/last_page:', width='stretch',
                      on_click=queue, args=('查看最终结果',))
            st.caption('推进回放会保留本轮对话。回退日期、更换公司或命题会开启新一轮。')
        else:
            st.caption('已到样本终点，不会自动获取之后的行情与公告。')
            st.button('回到判断日', key='chat_restart', icon=':material/replay:', width='stretch',
                      on_click=r.change, args=(ctx,), kwargs={'day':h['as_of']})


def message(text, style=''):
    st.html(f'<div class="tt-msg {style}">{escape(text)}</div>')


def transcript(ctx, card):
    with st.container(height=326, key='transcript', border=False, autoscroll=True):
        if not ctx['turns']:
            h = card['h']
            with st.chat_message('assistant', avatar=':material/hub:'):
                message(f"我们正在看 {ctx['day']} 的{r.company(ctx['code'])}。")
                previous = f"从 {pct(h['prev_prob'])} 变为 " if h['prev_prob'] is not None and h['prev_prob'] != h['prob'] else '是 '
                message(f"「{card['claim']}」的预测概率{previous}{pct(h['prob'])}。")
                if not card['outcome']:
                    if card['task']['metric'] == 'revenue_yoy':
                        message('试着问「还差多少营收？」或「如果单季只有 20 亿呢？」我会用当时已披露的财报试算。')
                    message('输入「我预测 70%」留下你的判断，再推进回放，看看谁的误差更小。')
                else:
                    message('现在可以核对实际结果，或问「为什么做出这个判断？」查看当时的理由。')
        for turn in ctx['turns']:
            with st.chat_message('user', avatar=':material/person:'):
                message(turn['question'])
            with st.chat_message('assistant', avatar=':material/hub:'):
                st.html(f'<div class="tt-over">{r.company(ctx["code"])}　·　{turn["day"]}　·　本地核查</div>')
                message(turn['answer'])
                if turn.get('interpretation'):
                    message('模型补充解读（未经核验）\n'+turn['interpretation'], 'tt-interpretation')


def references(turn):
    if turn['report']:
        row = turn['report']
        ann_id = str(row['source_ann_id'])
        path = C.PDF / (ann_id + '.pdf')
        start, _, end = row['source_pages'].partition('-')
        if path.is_file():
            with st.expander(f"核对财报原页 · {row['announce_date']} · 第 {row['source_pages']} 页"):
                page = st.selectbox('财报页码', range(int(start), int(end or start)+1), key='report_'+ann_id)
                if st.toggle('显示该页', key='show_report_'+ann_id):
                    try:
                        st.image(data.page_image(ann_id, page, data.stamp(path)), width='stretch')
                    except (ValueError, RuntimeError, OSError, IndexError):
                        st.warning('原页暂时无法打开，请检查本地 PDF。')
    if not turn['sources']:
        return
    with st.expander('本次回答的公告原文 · '+str(len(turn['sources']))+' 条'):
        for i, ev in enumerate(turn['sources']):
            message(r.citation(ev))
            st.text(ev['text'])
            path = C.PDF / (str(ev['ann_id']) + '.pdf')
            if path.is_file() and st.toggle('查看本页 PDF', key=f"source_{i}_{ev['id']}"):
                try:
                    st.image(data.page_image(str(ev['ann_id']), int(ev['page']), data.stamp(path)), width='stretch')
                except (ValueError, RuntimeError, OSError, IndexError):
                    st.warning('原页暂时无法打开，请检查本地 PDF。')


def extra(ctx):
    last = ctx['turns'][-1]
    references(last)
    with st.expander('模型补充解读（可选）'):
        settings = dotenv_values(C.ROOT/'.env')
        if not all(os.getenv(key) or settings.get(key) for key in ('LLM_API_KEY', 'LLM_BASE_URL', 'LLM_MODEL')):
            st.caption('未配置模型。默认使用本地查询与核验，不需要密钥。若需要模型解读，请按 README 配置本目录的 .env，重启后再使用。')
            return
        st.caption('仅点击下方按钮才会发送当前公司、命题、可见财报数据、最近 3 轮问答及至多 3 段引用至已配置的模型服务，可能产生费用。请勿输入敏感信息。')
        if st.button('同意发送并解读这一次', key='interpret', disabled=bool(last.get('interpretation'))):
            with st.spinner('正在请求模型补充解读…'):
                try:
                    text = r.interpret(ctx)
                except Exception:
                    st.warning('模型请求失败，已保留本地核查结果。请检查配置或网络。')
                    return
            if text.strip():
                last['interpretation'] = text.strip()[:2000]
                st.rerun()
            else:
                st.warning('服务未返回解读。已保留本地结果。')
    history = '\n\n'.join(f"{t['day']}　{r.company(ctx['code'])}\n问：{t['question']}\n本地核查：{t['answer']}"
                            + ('\n模型补充（未核验）：'+t['interpretation'] if t.get('interpretation') else '')
                            for t in ctx['turns'])
    st.download_button('导出本轮对话', (ctx['name']+' · '+ctx['tid']+'\n'+history).encode('utf-8-sig'),
                       file_name=f"{ctx['code']}_{ctx['day']}_对话.txt", mime='text/plain',
                       icon=':material/download:', on_click='ignore', type='tertiary')


def render(entries):
    if st.session_state.get('research', {}).get('name') not in entries:
        name = next(iter(entries))
        code = next(code for code in C.UNIVERSE if code in entries[name]['codes'])
        st.session_state.research = r.start(name, code)
    ctx = st.session_state.research
    question = st.session_state.pop('pending_question', None)
    if question:
        r.respond(ctx, question)
    name, code, day = ctx['name'], ctx['code'], ctx['day']
    codes = [c for c in C.UNIVERSE if c in entries[name]['codes']]
    dates = sorted({*r.calendar(name, code),day})
    cards = r.board(name, code, day)
    card = cards[ctx['tid']]
    result = data.stock(name, code)
    filters(ctx, codes, cards, dates)
    context, chat = st.columns([1,2.2], gap='medium')
    with context:
        sidebar(ctx, card, dates, result)
    with chat.container(key='panel_chat'):
        with st.container(horizontal=True, vertical_alignment='center'):
            st.html('<div class="tt-row"><div class="tt-h">投研对话</div><span class="tt-label tt-good">本地检索</span></div>')
            st.button('清空本轮', key='chat_clear', icon=':material/delete_outline:', type='tertiary',
                      on_click=clear, disabled=not ctx['turns'])
        transcript(ctx, card)
        with st.container(horizontal=True, key='chat_examples', gap='xsmall'):
            samples = ['为什么调整？', '核对财报数字', '独立重估呢？', '股价呢？', '验证结果']
            if not card['outcome'] and card['task']['metric'] == 'revenue_yoy':
                samples.insert(1, '还差多少营收？')
            for idx, q in enumerate(samples):
                st.button(q, key=f'suggest_{idx}', size='small', on_click=queue, args=(q,))
        st.chat_input('追问这家公司，或输入「搜索公告：研发费用」', key='question', max_chars=400,
                      on_submit=queue, submit_mode='disable')
        st.caption('按回放日期查询存档，不是实时荐股。默认不调用模型，仅在本次会话保留最近 12 轮。')
        if ctx['turns']:
            extra(ctx)
