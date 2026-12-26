"""Presentation of live observations. Never inject them into the historical TimeGate."""
from html import escape
import re
from statistics import mean
import pandas as pd
import streamlit as st

import config as C
import dashboard_data as data
import forward as f
import live_tracker as live
import live_sources as src
import navigation
from views import pct


@st.cache_resource(show_spinner=False,on_release=lambda worker:worker.stop())
def start_worker():
    return live.Worker()


def snapshot():
    path=live.ROOT/live.STATE
    state=data.read(path) if path.is_file() else live.empty()
    if not state['tasks']:f.update(state,live.clock().strftime('%F %T'))
    return state


def company(code):return C.UNIVERSE[code]['name']


def go(page,code,sub=None):
    st.session_state.watch_code=code
    st.session_state.live_company=code
    st.session_state.page=page
    if sub:
        st.session_state.more_sub=sub
    st.session_state.chat_scope='动态跟踪'


def go_research(code):
    st.session_state.v4_research_company=code
    st.session_state.v4_research_section="原文证据核查"
    st.session_state.more_sub="受控研究与证据核查"
    st.session_state.page="研究后台"


def attach_prices(rows,state):
    for code,item in rows.items():
        daily=state['daily'].get(code)
        if daily:
            frame=pd.DataFrame(sorted(daily.items()),columns=['date','close'])
            frame['pct_chg']=frame.close.pct_change()*100
            item['prices']=frame
        q=state['quotes'].get(code)
        if q and (item['prices'].empty or q['time'][:10]>=item['prices'].iloc[-1].date):item['quote']=q


@st.fragment(run_every='10s')
def status_line(version,worker):
    if data.stamp(live.ROOT/live.STATE)!=version:
        st.rerun()
    state=snapshot()
    warnings=[job for job,r in state['jobs'].items() if r['errors']]
    busy=worker and (worker.busy or worker.wakeup.is_set())
    if busy:label='正在同步'; tone='blue'
    elif not worker:label='手动模式';tone='gray'
    elif warnings or state.get('calendar_error') or state.get('export_error') or worker.problem:label='部分异常 · 保留缓存';tone='orange'
    elif not state.get('last_success'):label='等待首次同步';tone='gray'
    else:label='自动更新已开启';tone='green'
    with st.container(horizontal=True,vertical_alignment='center',gap='medium'):
        st.subheader('公司跟踪',anchor=False,width='content')
        st.badge(label,icon=':material/sync:' if busy else ':material/circle:',color=tone)
        st.caption('上次成功取数：'+(state['last_success'] or '暂无')+'  北京时间',width='stretch')
        if st.button('手动刷新',icon=':material/refresh:',key='sync_now',disabled=bool(busy)):
            if worker:
                worker.request()
                st.rerun(scope='fragment')
            else:
                try:
                    with st.spinner('同步八家公司和指数…'):live.run(manual=True)
                    st.rerun()
                except live.Timeout:st.info('另一轮同步正在进行。')
    if worker and worker.problem:st.warning(worker.problem)
    if state.get('calendar_error'):st.warning('深交所日历：'+state['calendar_error'])
    if state.get('export_error'):st.warning(state['export_error'])
    if warnings:st.warning('、'.join(live.JOBS[k] for k in warnings)+' 未全部更新，详见同步记录。')
    if state['pending_reports']:st.info('已发现新财报公告，等待结构化指标：'+'、'.join(map(company,state['pending_reports'])))


def feed_item(event):
    text=escape(event['title'])
    if event.get('url','').startswith('https://'):
        text=f'<a href="{escape(event["url"],quote=True)}" target="_blank" rel="noopener noreferrer">{text}</a>'
    st.html(f'<div class="tt-copy"><span class="tt-note">{event["time"][5:16]}　{escape(event.get("label", ""))}　</span>{text}</div>')


def sync_header(state,worker):
    status_line(data.stamp(live.ROOT/live.STATE),worker)
    alerts=[a for a in state['alerts'] if a['seen']>st.session_state.get('read_until','')]
    details,notice=st.columns([1,1.4])
    with details.expander('更新频率与各来源同步记录'):
        st.caption('后台随工作台运行。取数时间不是成交时间，实际日期以数据源为准。')
        for k,title in live.JOBS.items():
            info=state['jobs'].get(k,{})
            st.markdown(f'**{title}** · {live.CYCLE[k]} · {src.SOURCES[k]}')
            st.caption(f"上次检查 {info.get('attempt','未检查')}　完整成功 {info.get('ok','暂无')}")
            if info.get('errors'):st.text('；'.join(info['errors']))
        st.caption('交易日按深交所月历。结构化财报缺字段时不评分，未联网时展示缓存。')
    with notice.expander(f'新公告与重大事件提醒  ·  {len(alerts)} 条未读',icon=':material/notifications:'):
        if not state['alerts']:st.caption('首次同步只建立基线。之后的新公告、重要标题与涨跌异动会显示在这里。')
        if alerts and st.button('本次会话标为已读'):
            st.session_state.read_until=max(a['seen'] for a in alerts);st.rerun()
        for e in reversed(state['alerts'][-20:]):feed_item({**e,'label':company(e['code'])+' · '+live.JOBS[e['kind']]})


def focus(state,code):
    views=[v for v in reversed(state['views']) if v['code']==code]
    with st.container(key='panel_active_view'):
        with st.container(horizontal=True,vertical_alignment='center'):
            st.markdown('**当前研究判断**',width='content')
            st.badge(views[0]['stance'] if views else '待取数',color='green')
        if views:
            v=views[0];st.write(v['detail'])
            st.caption(f"{v['time']} · 本地规则复核，不是交易指令")
        ideas=[t for t in state['tasks'].values() if t['code']==code and 'outcome' not in t and t['metric']=='revenue_yoy']
        if ideas:
            task=next((t for t in ideas if t['period']=='20270331'),ideas[0])
            st.markdown(f"**{task['claim']}**　{pct(task['p'])} · 统计基线，待实际披露")
        with st.container(horizontal=True):
            st.button('进入投研问答',key='live_chat',type='primary',icon=':material/forum:',on_click=go,args=('投研问答',code))
            st.button('查看预测任务',key='live_tasks',on_click=go,args=('研究后台',code,'2027 前瞻任务表'))
            st.button('核验原文与实验',key='live_research',on_click=go_research,args=(code,))
        with st.expander(f'观点变化记录 · {len(views)} 次复核'):
            for v in views[:20]:
                st.markdown(f"**{v['time']}**　{v['before']} → {v['stance']}")
                st.text(v['reason']);st.caption(v['detail'])
            st.caption('同一事件不重复提醒；关注点不变的复核也会留下触发依据。完整记录见 04_动态跟踪。')


def intelligence(state,code):
    with st.container(key='panel_intel'):
        st.markdown('**'+company(code)+' · 公司情报**')
        section=st.segmented_control('查看情报',['公告','新闻舆情','财报'],default='公告',required=True,key='info_kind',label_visibility='collapsed')
        key={'公告':'ann','新闻舆情':'news','财报':'fund'}[section]
        rows=state[key].get(code,[])
        st.caption(src.SOURCES[key]+' · 上次取数 '+state['checked'].get(key,{}).get(code,'暂无'))
        if not rows:st.info('暂无可用缓存。');return
        if key=='fund':
            st.dataframe(pd.DataFrame([{'报告期':r['period'],'公告日':r['date'],**{v[1]:format_metric(r.get(k)) for k,v in f.METRICS.items()}} for r in rows[:6]]),
                         hide_index=True,alt='最近六期累计营收、归母净利润同比与销售毛利率')
        else:
            if key=='news':st.caption('仅按标题关键词标注，行业相关不等于公司事件。点击标题查看原文。')
            with st.container(height=292,border=False):
                for event in rows[:25]:feed_item(event)


def format_metric(val):return '暂无' if val is None else f'{val:.2f}%'


def task_status(t,state):
    if 'outcome' in t:return ('成立' if t['outcome'] else '不成立')+' · '+t['resolve_date']
    day=live.clock().date().isoformat()
    if 'benchmark' in t:
        if day<'2027-01-01':return '等待 2027 年开市'
        common=state['daily'].get(t['code'],{}).keys() & state['daily'].get(t['benchmark'],{}).keys()
        n=sum('2027-01-01'<=d<=day for d in common)
        return f'等待共同日线 · {n}/21' if n<21 else '需核查起始日线'
    if day.replace('-','')<t['period']:return '报告期未结束'
    if any(r['period']==t['period'] for r in state['fund'].get(t['code'],[])):return '缺该指标，暂不计分'
    return '等待实际报表数据'


def tasks_page():
    state=snapshot();tasks=list(state['tasks'].values());done=[t for t in tasks if 'outcome' in t]
    st.subheader('预测任务',anchor=False)
    scope=st.segmented_control('样本',['前瞻跟踪','近期已验证'],default='前瞻跟踪',required=True,key='task_scope',label_visibility='collapsed')
    if scope=='近期已验证':
        recent=f.recent(); st.caption('每家公司取最近一期前三季度营收命题和最后一个 20 日行情命题。仅为快捷入口，历史 126 项完整保留。')
        options=recent.to_dict('records')
        selected=st.selectbox('回放命题',range(len(options)),format_func=lambda i: options[i]['验证日']+' · '+options[i]['公司']+' · '+options[i]['命题'])
        item=options[selected]
        st.button('在主图中查看',type='primary',key='recent_replay',on_click=navigation.replay,
                  args=('pro-full',item['证券代码'],C.RESOLVE_END,item['任务编号']))
        st.dataframe(recent[['公司','命题','末次判断日','最终概率','验证日','实际值','单位','真实标签','最终Brier']],hide_index=True,
                     alt='八家公司的十六个近期已验证命题，含最终概率及真实结果')
        return
    st.caption(f"{f.ISSUED} 登记 · 8 家公司 · 128 项（2026 年报 24，2027 年 104） · 已验证 {len(done)} 项 · 与历史成绩分开")
    if done:st.write(f"已验证部分：首次 Brier {mean(t['first_brier'] for t in done):.4f}，验证前 Brier {mean(t['brier'] for t in done):.4f}。")
    with st.container(key='panel_new_tasks'):
        a,b,c=st.columns([1,1,1]);codes=['全部',*C.UNIVERSE]
        selected=a.selectbox('公司',codes,index=codes.index(st.session_state.get('watch_code','全部')),format_func=lambda x:company(x) if x!='全部' else x,key='forward_code')
        period=b.selectbox('报告期 / 窗口',['全部',*f.PERIODS],format_func=lambda k:f.PERIODS.get(k,k),key='forward_period')
        status=c.selectbox('进度',['全部','跟踪中','已验证'],key='forward_status')
        rows=[t for t in tasks if selected in ('全部',t['code']) and period in ('全部',t['period']) and
              status in ('全部','已验证' if 'outcome' in t else '跟踪中')]
        if not rows:st.info('该组合尚无记录。未出结果的命题不会提前计分。');return
        choices={t['id']:t for t in rows}
        key=st.selectbox('查看判断依据',list(choices),format_func=lambda k:company(choices[k]['code'])+' · '+choices[k]['claim'],key='forward_item')
        t=choices[key]
        st.markdown(f"**{company(t['code'])} · {t['claim']}**")
        st.markdown(f"**当前概率 {pct(t['p'])}**　·　首次 {pct(t['history'][0]['p'])}　·　{task_status(t,state)}")
        st.write(f.describe(t));st.caption('本地频率基线，未经样本外校准，不是模型新推理。'+('首个共同交易日收盘到第 21 个共同交易日收盘，收益差严格大于零。' if 'benchmark' in t else '使用公司累计指标，严格高于门槛才算成立。新财报只更新后续报告期。'))
        if 'outcome' in t:st.write(f"{t['source']} · 实际 {t['actual']:.4f}{' 个百分点' if 'benchmark' in t else '%'} · 计分概率 {pct(t['scored_p'])} · Brier {t['brier']:.4f}")
        if len(t['history'])>1:
            with st.expander('查看每次概率修订'):
                for h in t['history']:st.write(f"{h['time']}　{pct(h['p'])}　{h['reason']}　{h['basis']}")
    st.dataframe([{'公司':company(t['code']),'命题':t['claim'],'首次':pct(t['history'][0]['p']),'当前':pct(t['p']),
                    '状态':task_status(t,state),'Brier':t.get('brier')} for t in rows],hide_index=True,alt='前瞻命题、首次与当前概率、验证进度和已知结果得分')
    st.download_button(f'导出筛选结果 · {len(rows)} 项',f.export(rows).to_csv(index=False).encode('utf-8-sig'),'前瞻跟踪.csv','text/csv',on_click='ignore')


def answer(state,code,q):
    head=company(code)+' · '
    if re.search('买入|卖出|目标价|荐股',q):return head+'这里提供可核查的研究信息，不给买卖指令或目标价。可以查询公告、报价或 2027 年命题。'
    if re.search('2027|27年|预测|概率|一季报|半年报|三季报|年报|跑赢',q):
        if re.search('2026|26年',q) and re.search('一季|半年|三季|Q[13]',q):return head+'这是已结束的历史任务，请切换到历史回放核对。'
        period=('2027-EX20' if re.search('跑赢|交易日|行情|股价',q) else '20261231' if '2026' in q or '26年' in q else
                '20270630' if re.search('半年|中报|H1',q) else '20270930' if re.search('三季|Q3',q) else '20271231' if re.search('全年|年报|2027年(?:的)?(?:净利润|营收|业绩|毛利率)|27年(?:的)?(?:净利润|营收|业绩|毛利率)',q) else '20270331')
        metric='net_profit_yoy' if re.search('净利|利润',q) else 'gross_margin' if '毛利' in q else 'revenue_yoy'
        t=next(x for x in state['tasks'].values() if x['code']==code and x['period']==period and ('benchmark' in x or x['metric']==metric))
        return head+t['claim']+'。'+f.describe(t)+'\n'+task_status(t,state)+'。这是未校准的本地基线，非实时投资建议。'
    if re.search('新闻|舆情|公告|消息',q):
        key='news' if re.search('新闻|舆情',q) else 'ann';events=state[key].get(code,[])
        return head+src.SOURCES[key]+'（标题线索）\n'+('\n'.join(e['time'][:16]+'　'+e['title'] for e in events[:4]) or '暂无可用缓存。')
    if re.search('股价|报价|价格|收盘|涨跌',q):
        quote=state['quotes'].get(code); daily=state['daily'].get(code,{})
        if daily and ('收盘' in q or not quote or max(daily)>quote['time'][:10]):return head+f'{max(daily)} 收盘 {daily[max(daily)]:.2f} 元（前复权）。'
        if not quote:return head+'暂无有效报价。'
        return head+f"腾讯行情 {quote['time']} 报价 {quote['price']:.2f} 元，当日 {quote['change']:+.2f}%。请以来源时间为准。"
    if re.search('营收|财报|毛利|净利',q):
        row=next(iter(state['fund'].get(code,[])),None)
        if not row:return head+'暂无财报数据。'
        return head+row['period']+'（公告日 '+row['date']+'）\n'+'；'.join(label[1]+' '+format_metric(row[k]) for k,label in f.METRICS.items())
    view=next((v for v in reversed(state['views']) if v['code']==code),None)
    if view and re.search('更新|观点|变化|判断|调整|分析|理由|为什么|风险',q):
        return head+view['time']+'　'+view['before']+' → '+view['stance']+'\n'+view['reason']+'\n'+view['detail']
    return head+'可问「最新公告」「现在的股价」「观点有什么变化」「2027 年报毛利率预测」。历史时点的试算和原页核验请切到历史回放。'


def chat():
    import ai_helper as ai

    s=snapshot();codes=list(C.UNIVERSE)
    if 'next_live_code' in st.session_state:
        st.session_state.live_company=st.session_state.pop('next_live_code')
    st.session_state.setdefault('live_company',st.session_state.get('watch_code',codes[0]))
    with st.container(key='panel_chat'):
        c_sel, c_tog = st.columns([2.5, 1.5], vertical_alignment='bottom')
        code=c_sel.selectbox('聚焦公司',codes,format_func=company,key='live_company')
        llm_ready = ai.is_configured()
        use_ai = c_tog.toggle(
            f"AI 自由问答（{ai.interactive_model()}）" if llm_ready else "AI 自由问答（需配置 API Key）",
            value=llm_ready,
            disabled=not llm_ready,
            key='live_use_ai',
        )
        if use_ai:
            st.caption('动态跟踪 · 最近取数 '+(s['last_success'] or '暂无')+' · AI 基于实时行情、多期财报、公告与新闻自由作答（不提供买卖指令）。')
        else:
            st.caption('动态跟踪 · 最近取数 '+(s['last_success'] or '暂无')+' · 本地规则检索模式（配置 API Key 后自动开启 AI 自由问答）。')
        if any(j['errors'] for j in s['jobs'].values()):st.warning('部分来源未同步成功，请在「更多 → 原始行情与同步」查看来源状态。')
        history=st.session_state.setdefault('dynamic_messages',[])
        with st.container(horizontal=True):
            sample=None
            presets = (
                ['最近有什么核心变化？', '当前主要风险是什么？', '寒武纪和海光信息谁的成长更稳？', '最新公告', '2027 一季报预测']
                if use_ai else
                ['最新报价','最新公告','新闻舆情','观点变化','2027 一季报预测']
            )
            for label in presets:
                if st.button(label,key='live_'+label,size='small'):sample=label
            if st.button('清空动态对话',type='tertiary',size='small'):history.clear()
        box=st.container()
        q=st.chat_input('自由提问，例如「寒武纪和海光信息谁更稳？」「海光信息最新公告」',key='live_query',max_chars=300) or sample
        if q:
            target=next((c for c in codes if company(c) in q or c in q),code)
            if target!=code:
                st.session_state.next_live_code=target
                st.session_state.watch_code=target
            lookup=q
            if history and re.fullmatch(r'.{2,8}呢[？?]?',q) and (target!=code or company(target) in q):lookup=history[-1][2]
            if use_ai:
                with st.spinner('AI 正在查阅实时财报、公告与新闻…'):
                    try:
                        reply, model_used = ai.answer_live_llm(s, target, q, history)
                        resp = reply + f"\n\n—— 基于实时缓存生成 · 模型：{model_used}"
                    except Exception:
                        resp = answer(s, target, lookup) + "\n\n（AI 临时不可用，已自动降级为本地规则检索）"
            else:
                resp = answer(s, target, lookup)
            history.append((q, resp, lookup));del history[:-12]
            if target!=code:st.rerun()
        with box:
            if not history:st.info('可直接点击上方快捷问题，或自由输入公司名与问题（支持跨公司对比与风险分析）。切换「历史回放」可核验历史证据。')
            for q,response,_ in history:
                with st.chat_message('user'):st.text(q)
                with st.chat_message('assistant'):
                    if use_ai or '—— 基于实时缓存生成' in response:
                        st.markdown(response)
                    else:
                        st.text(response)
