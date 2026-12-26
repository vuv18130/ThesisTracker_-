"""Dynamic quotes plus explicit links back to the frozen classroom archive."""
from base64 import b64encode
from html import escape

import plotly.graph_objects as go
import streamlit as st

import config as C
import live_ui
import navigation
import research as r
from views import MODES, direction, pct, status


def select_company(code):
    st.session_state.watch_code = code


def colour(change):
    return '#bf4244' if change > 0 else '#087b70' if change < 0 else '#657788'


def sparkline(frame):
    values = frame.close.tail(20).to_list()
    if len(values) < 2:
        return '<span class="tt-spark">—</span>'
    lo, hi = min(values), max(values)
    points = ' '.join(f'{i*92/(len(values)-1):.1f},{27-24*(p-lo)/(hi-lo or 1):.1f}' for i,p in enumerate(values))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="-1 0 94 30">'
           f'<polyline points="{points}" fill="none" stroke="{colour(values[-1]-values[0])}" '
           'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    encoded = b64encode(svg.encode('ascii')).decode('ascii')
    return f'<img class="tt-spark" alt="" src="data:image/svg+xml;base64,{encoded}">'


def watch(rows, selected, active):
    dates = {x['prices'].iloc[-1].date for x in rows.values() if not x['prices'].empty}
    as_of = ('报价时间见详情' if active else '离线日线快照')
    with st.container(key='panel_watch'):
        st.html(f'<div class="tt-row"><div class="tt-h">跟踪列表 <span class="tt-count">{len(rows)}</span></div>'
                f'<span class="tt-note">{as_of}</span></div>'
                '<div class="tt-watch-head"><span>公司</span><div class="tt-quote-row"><span class="tt-spark">近 20 日</span>'
                '<span>价格</span><span>日涨跌</span></div></div>')
        for code, item in rows.items():
            frame = item['prices']
            with st.container(key=('active_' if code == selected else 'watch_') + code):
                name, market = st.columns([1, 2.2], gap=None, vertical_alignment='center')
                name.button(f'**{r.company(code)}**  \n{code}', key='pick_'+code, type='tertiary',
                            on_click=select_company, args=(code,), width='stretch')
                if frame.empty:
                    market.caption('暂无日线')
                    continue
                last = frame.iloc[-1]
                quote = item.get('quote')
                value = quote['price'] if quote else last.close
                change = quote['change'] if quote else last.pct_chg
                date = '' if quote else f'<small>{last.date[5:]} 收盘</small>'
                market.html(f'<div class="tt-quote-row">{sparkline(frame)}<span>{value:,.2f}{date}</span>'
                            f'<span style="color:{colour(change)}">{change:+.2f}%</span></div>')
        st.html('<div class="tt-note tt-foot">价格单位：元 · 曲线为前复权收盘价</div>')


def price_chart(frame, n, code):
    history = frame.tail(n)
    if history.empty:
        st.info('暂无该公司的行情文件。')
        return
    prices = history.close.to_list()
    days = history.date.to_list()
    lo, hi = min(prices), max(prices)
    gap = (hi-lo or 1)*.14
    ticks = sorted(set(round((len(days)-1)*i/4) for i in range(5)))
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=days, y=prices, mode='lines', fill='tozeroy', fillcolor='rgba(16, 153, 131, .09)',
                             line=dict(color='#078477', width=2.5), name='收盘',
                             hovertemplate='%{x}<br>收盘 %{y:,.2f} 元<extra></extra>'))
    fig.add_trace(go.Scatter(x=days[-1:], y=prices[-1:], mode='markers', hoverinfo='skip',
                             marker=dict(color='#078477', size=9, line=dict(color='#fff', width=1.5))))
    fig.update_layout(height=202, margin=dict(l=4,r=13,t=5,b=2), showlegend=False,
                      plot_bgcolor='white', paper_bgcolor='white', hovermode='x',
                      font=dict(size=12,color='#60798b', family='Microsoft YaHei UI, sans-serif'),
                      xaxis=dict(type='category', tickmode='array', tickvals=[days[i] for i in ticks],
                                 ticktext=[days[i][5:].replace('-', '/') for i in ticks], fixedrange=True,
                                 showgrid=False, automargin=True, ticklabelstandoff=5, range=[-.3,len(days)-.7]),
                      yaxis=dict(range=[lo-gap,hi+gap], fixedrange=True, nticks=5, automargin=True,
                                 gridcolor='#e6edf1', gridwidth=1, zeroline=False, ticklabelstandoff=7))
    st.plotly_chart(fig, theme=None, config={'displayModeBar':False}, width='stretch', key='close_chart',
                    alt=f'{r.company(code)}，{days[0]} 到 {days[-1]} 收盘价最低 {lo:.2f}、最高 {hi:.2f} 元。')


def company_view(name, code, item, state):
    frame = item['prices']
    profile = C.UNIVERSE[code]
    with st.container(key='panel_quote'):
        title, periods = st.columns([1,1], vertical_alignment='center')
        title.html(f'<div class="tt-title">{r.company(code)} <small>{code}</small></div>'
                   f'<div class="tt-note">{profile["board"]}　·　{profile["segment"]}</div>')
        n = periods.segmented_control('走势图范围', [20,60,120], format_func=lambda i: f'{i} 日',
                                      default=60, key='periods', required=True, label_visibility='collapsed')
        if not frame.empty:
            last = frame.iloc[-1]
            quote = item.get('quote')
            if quote:
                value, change = quote['price'],quote['change']
                description = f"报价 {quote['time']} · 日线至 {last.date}"
            else:
                value, change = last.close,last.pct_chg
                description = f'{last.date} 收盘 · 暂无更新报价'
            st.html(f'<div class="tt-quote-price"><b>{value:,.2f}</b>'
                    f'<strong style="color:{colour(change)}">{change:+.2f}%</strong>'
                    f'<span class="tt-note">{description}</span></div>')
        price_chart(frame, n, code)
        latest = state['ann'].get(code, [])
        if latest:
            doc = latest[0]
            st.html(f'<div class="tt-news"><span class="tt-over">最近披露</span>'
                    f'<span class="tt-note">{doc["time"][:10]}</span>{escape(doc["title"])}</div>')
    live_ui.focus(state,code)
    card, day = item['card'], item['day']
    h = card['h']
    with st.container(key='panel_focus'):
        badge = f'<span class="tt-label tt-good">{MODES[card["mode"]]}</span>'
        st.html(f'<div class="tt-row"><div class="tt-h">历史实验 · 研究命题</div>{badge}</div>'
                f'<div class="tt-focus-text">{escape(card["claim"])}</div>'
                f'<div class="tt-judgment"><b>{pct(h["prob"])}</b><span class="tt-over">{direction(h)}</span>'
                f'<span class="tt-note">{day} 最后判断</span></div>')
        context = (name, code, day, card['tid'])
        with st.container(horizontal=True, gap='small', vertical_alignment='center'):
            st.button('进入历史对话', key='home_chat', type='secondary', icon=':material/forum:',
                      on_click=navigation.chat, args=context)
            st.button('回放判断过程', key='home_replay', icon=':material/timeline:',
                      on_click=navigation.replay, args=context)
            st.button('查看最终结果', key='home_end', type='tertiary', icon=':material/arrow_forward:',
                      icon_position='right', on_click=navigation.replay, args=(name, code, C.RESOLVE_END, card['tid']))
    with st.expander(f'{r.company(code)} · 样本内披露记录与验证概况'):
        st.caption(f"截至 {C.RESOLVE_END} · {item['events']} 个节点 · {item['verified']}/{item['count']} 个命题已有结果 · 上述命题：{status(card)}")
        for doc in reversed(item['docs']):
            with st.container(horizontal=True, vertical_alignment='center'):
                st.html(f'<div class="tt-copy"><span class="tt-note">{doc["publish_date"]}　</span>{escape(doc["title"])}</div>')
                st.button('回到当天', key='go_'+str(doc['ann_id']), on_click=navigation.chat,
                          args=(name, code, doc['publish_date'], card['tid']), size='small')


def render(entries, worker=None):
    name = next(iter(entries))
    rows = r.watchlist(name, [code for code in C.UNIVERSE if code in entries[name]['codes']])
    if not rows:
        st.info('当前批次暂无可展示的公司。')
        return
    code = st.session_state.get('watch_code')
    if code not in rows:
        code = next(iter(rows))
    state = live_ui.snapshot()
    live_ui.sync_header(state,worker)
    live_ui.attach_prices(rows,state)
    left, right = st.columns([.95,1.5], gap='medium')
    with left:
        watch(rows, code, bool(state['quotes']))
        live_ui.intelligence(state,code)
    with right:
        company_view(name, code, rows[code],state)
