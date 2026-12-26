"""Local experiment launcher: credentials stay in .env; no model calls on page load."""
import os,sys,subprocess,re
import pandas as pd
import streamlit as st
from dotenv import dotenv_values
from filelock import FileLock,Timeout
import config as C
from views import MODES, pct
from dashboard_data import read, trial_scores


def busy(folder):
    try:
        with FileLock(str(folder/'run.lock'), timeout=0): return False
    except Timeout: return True


def launch(name,opts,workers):
    folder=C.RUNS/name
    folder.mkdir(exist_ok=True)
    cmd=[sys.executable,'-u','agent.py','--run-name',name,'--mode',opts['mode'],'--model',opts['model'],
         '--workers',str(workers),'--codes',*opts['codes'],'--tool-rounds',str(opts.get('tool_rounds',1))]
    if opts['anonymize']:cmd.append('--anonymize')
    if opts.get('selective'):cmd.append('--selective')
    with (folder/'process.log').open('ab') as log:
        proc=subprocess.Popen(cmd,cwd=C.ROOT,stdout=log,stderr=log,stdin=subprocess.DEVNULL,
            env={**os.environ,'PYTHONUTF8':'1'},creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    st.session_state['process']=proc


@st.fragment
def trial_panel(entries):
    with st.container(key='panel_trial'):
        st.html('<div class="tt-row"><div class="tt-h">自适应权重试算</div>'
                '<span class="tt-label tt-good">离线 · 零模型调用</span></div>')
        st.caption('用历史独立重估概率模拟更新。权重越大，越相信新判断；剩余部分沿用上次模拟值。首次判断始终取独立重估值。')
        if 'pro-stateless' not in entries:
            st.info('需要 pro-stateless 独立重估批次才能试算。')
            return
        left, right = st.columns(2)
        hard = left.slider('正式财报 · 新判断权重', 0, 100, 80, 5, format='%d%%', key='hard_weight')
        soft = right.slider('预告与快报 · 新判断权重', 0, 100, 60, 5, format='%d%%', key='soft_weight')
        if st.button('离线试算', icon=':material/calculate:', key='trial', type='primary'):
            st.session_state.trial_weights = (hard, soft)
        if st.session_state.get('trial_weights') != (hard, soft):
            return
        with st.spinner('正在按披露顺序计算…'):
            reports = trial_scores(entries, hard/100, soft/100)
        if not reports[-1]['final']['n']:
            st.info('没有可对齐的已验证任务。')
            return
        rows = []
        for report in reports:
            accuracy = report['update_dir_acc']
            rows.append({'方案': MODES[report['mode']] if report['run_name'] != 'trial' else f'本次模拟 · {hard}% / {soft}%',
                         '任务数': report['final']['n'], '最终 Brier': report['final']['brier'],
                         '翻转次数': report['flips'], '预测准确率': pct(report['final']['acc']),
                         '更新方向正确率': pct(accuracy) if accuracy is not None else '—'})
        scores = pd.DataFrame(rows)
        st.dataframe(scores, hide_index=True, width='stretch')
        difference = reports[-1]['final']['brier'] - reports[0]['final']['brier']
        flips = reports[-1]['flips'] - reports[0]['flips']
        st.caption(f'相对独立重估：Brier {difference:+.4f}（越低越好），翻转次数 {flips:+d}。'
                   '按共同任务回测，不改写任何批次；样本内试算不代表样本外表现。')
        st.download_button('导出试算结果', scores.to_csv(index=False).encode('utf-8-sig'),
                           f'adaptive_{hard}_{soft}.csv', 'text/csv', on_click='ignore')


def render(entries):
    st.subheader('实验管理')
    trial_panel(entries)
    cfg={**dotenv_values(C.ROOT/'.env'),**os.environ}
    ready=bool(cfg.get('LLM_API_KEY') and cfg.get('LLM_BASE_URL'))
    if not ready: st.info('当前为离线模式。历史回放、问答和评测均可使用；生成新预测需在本机 .env 配置模型地址和密钥。')
    folders = []
    for path in sorted(C.RUNS.glob('*/meta.json')):
        try:
            if read(path).get('dataset') == 'pit-v2':
                folders.append(path.parent)
        except (ValueError, OSError):
            continue
    proc=st.session_state.get('process')
    running=any(busy(p) for p in folders) or (proc is not None and proc.poll() is None)
    with st.container(key='panel_manager'):
        st.html('<div class="tt-h">模型实验</div>')
        selected=st.selectbox('实验批次',['新建实验']+[p.name for p in folders])
        if selected=='新建实验':
            a,b,c=st.columns(3)
            name=a.text_input('新批次名称',placeholder='例如 demo-full-01',max_chars=64)
            mode=b.selectbox('预测模式',['full','stateless','static'],format_func=MODES.get)
            model=c.text_input('模型名称',value=cfg.get('LLM_MODEL') or 'deepseek-chat')
            codes=st.multiselect('公司',list(C.UNIVERSE),default=['688256'],format_func=lambda c:C.UNIVERSE[c]['name'])
            a,b=st.columns(2)
            anon=a.checkbox('名称与代码脱敏',help='不保证无法通过财务数字、行业或公告编号推断身份。')
            selective=b.checkbox('选择性更新（实验）',disabled=mode!='full',help='仅有业绩预告时沿用已有毛利率判断，其他任务照常重估。') and mode=='full'
            opts=dict(codes=codes,mode=mode,model=model,anonymize=anon,selective=selective)
            valid=bool(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,63}',name)) and not (C.RUNS/name).exists()
            if name and not valid:st.warning('批次名已存在或无效。请用字母、数字、下划线或短横线。')
        else:
            name=selected;opts=read(C.RUNS/name/'meta.json');codes=opts['codes'];mode=opts['mode'];model=opts['model'];valid=True
            st.write(' / '.join([MODES[mode],model,*[C.UNIVERSE[c]['name'] for c in codes]]))
        workers=st.number_input('公司并发数',min_value=1,max_value=8,value=2)
        steps=0; missing=set()
        for code in codes:
            stream=read(C.EVENTS/f'{code}.json')
            docs=stream['baseline_docs'][-2:]; n=1
            if mode!='static':
                docs+=[d for e in stream['events'] for d in e['docs']];n+=len(stream['events'])
            missing.update(d['ann_id'] for d in docs if not (C.PDF/(d['ann_id']+'.pdf')).exists())
            if selected!='新建实验':
                path=C.RUNS/name/code/'checkpoint.json'
                if (path.parent/'result.json').exists(): n=0
                elif path.exists():n-=read(path)['next_step']
            steps+=n
        sample=[read(p) for p in (C.RUNS/('pro-'+mode)).glob('*/result.json')]
        hist=sum(sum(d['usage'][k] for k in ['prompt_tokens','completion_tokens']) for d in sample)
        base=sum(len({h['event_id'] for h in d['history']}) for d in sample)
        st.caption(f'剩余 {steps} 个节点 · 依据历史均值估计约 {round(hist*steps/base):,} tokens（非费用上限，重试会额外消耗）' if base else f'剩余 {steps} 节点')
        if missing: st.warning(f'缺少 {len(missing)} 份原文，请先运行 prepare_pdfs.py。')
        scope = (selected, name, mode, model, tuple(codes), opts['anonymize'], opts.get('selective'), workers, cfg.get('LLM_BASE_URL'))
        if st.session_state.get('consent_scope') != scope:
            st.session_state.consent_scope = scope
            st.session_state.consent = False
        consent=st.checkbox('我确认将公告与预测发送至已配置的模型服务，并承担相应调用费用。',key='consent')
        if st.button('启动实验' if selected=='新建实验' else '从断点继续',type='primary',disabled=running or not (steps and valid and model.strip() and ready and consent) or bool(missing)):
            launch(name,opts,workers);st.rerun()
    st.caption('同一时间仅在本页面启动一个批次。暂停会等进行中的节点结束，已完成公司不会重复计费。')
    @st.fragment(run_every=3 if running else None)
    def progress():
        if running and (proc is None or proc.poll() is not None) and not any(busy(folder) for folder in folders):
            st.rerun()
        if st.button('刷新状态',icon=':material/refresh:'): st.rerun()
        for p in sorted(C.RUNS.glob('*/process.log'),key=lambda p:p.stat().st_mtime,reverse=True):
            folder=p.parent;meta=folder/'meta.json'
            if not meta.exists():
                st.write(folder.name,'正在准备或启动失败');st.code(p.read_text('utf8',errors='replace')[-450:]);continue
            d=read(meta);active=busy(folder);flag=folder/'pause.flag';total=done=0
            for code in d['codes']:
                cp=folder/code/'checkpoint.json';n=1 if d['mode']=='static' else len(read(C.EVENTS/f'{code}.json')['events'])+1
                total+=n;done+=n if (cp.parent/'result.json').exists() else min(n-1,read(cp)['next_step']) if cp.exists() else 0
            state='已完成' if done==total else '暂停中' if active and flag.exists() else '运行中' if active else '已暂停' if flag.exists() else '中断，可重试'
            st.progress(done/total,text=f'{folder.name} · {state} · {done}/{total}')
            if active and st.button('节点结束后暂停',key='pause'+folder.name):flag.touch();st.rerun()
            with st.expander('运行日志 · '+folder.name):st.code(p.read_text('utf8',errors='replace')[-1200:])
    progress()
