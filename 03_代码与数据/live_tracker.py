"""One scheduler per local workspace, with an isolated atomic tracking store."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timedelta,timezone
from pathlib import Path
import argparse
import csv
import io
import json
import threading
from uuid import uuid4
from filelock import FileLock,Timeout
import requests
import config as C
import forward
import live_sources as src
from records import save

BJ=timezone(timedelta(hours=8))
ROOT=C.ROOT.parent/'04_动态跟踪'
STATE='跟踪状态.json'
JOBS={'quotes':'股票报价','daily':'收盘及日线','ann':'公司公告','news':'新闻舆情','fund':'财务报表','verify':'预测验证'}
CYCLE={'quotes':'交易时段 5 分钟','daily':'交易日 16:30','ann':'30 分钟','news':'60 分钟',
       'fund':'每天及新财报公告','verify':'每天及数据到达后'}


def clock():return datetime.now(BJ).replace(microsecond=0)


def empty():
    return dict(schema=1,jobs={},quotes={},daily={},ann={},news={},fund={},tasks={},views=[],alerts=[],
                calendar={},last_success='',pending_reports={},checked={})


def read(root=ROOT):
    path=root/STATE
    if not path.is_file():return empty()
    state=json.loads(path.read_text('utf8'))
    if state.get('schema')!=1:raise ValueError('动态跟踪文件版本不兼容，未覆盖原文件')
    return state


def due(state,now,trading):
    """Keep the closing slot independent from any morning/manual refresh."""
    day=now.date().isoformat();hm=now.strftime('%H:%M');out=[]
    for job in JOBS:
        info=state['jobs'].get(job,{})
        last=info.get('attempt',''); day_last=last[:10]
        age=(now-datetime.fromisoformat(last).replace(tzinfo=BJ)).total_seconds() if last else float('inf')
        retry=bool(info.get('errors')) and age>=300
        if job=='quotes':
            ready=trading and ('09:30'<=hm<='11:30' or '13:00'<=hm<='15:00') and (age>=300 or last[11:16]<'09:30' or last[11:16]<'13:00'<=hm)
        elif job=='daily':
            ready=not info or (trading and hm>='16:30' and (day_last!=day or last[11:16]<'16:30' or retry))
            # Catch up after a missed close, even if restarted on a weekend.
            if info and not ready:
                closed=[d for d,yes in state.get('calendar',{}).items() if yes and (d<day or (d==day and hm>='16:30'))]
                ready=bool(closed and last<max(closed)+' 16:30:00') or retry
        elif job in ('news','ann'):
            ready=age>=(3600 if job=='news' else 1800) or retry
        else:
            ready=day_last!=day or retry or (job=='fund' and bool(state.get('pending_reports')) and age>=1800)
        if ready:out.append(job)
    return out


def error_text(exc):
    if isinstance(exc,requests.exceptions.HTTPError):return f'HTTP {exc.response.status_code}'
    if isinstance(exc,requests.exceptions.Timeout):return '连接超时'
    if isinstance(exc,requests.exceptions.RequestException):return '网络连接失败'
    if type(exc) is ValueError:return str(exc)[:70]
    return type(exc).__name__


def is_trading(state,now):
    day=now.date().isoformat()
    if day not in state['calendar'] and state.get('calendar_attempt','')<= (now-timedelta(hours=1)).strftime('%F %T'):
        state['calendar_attempt']=now.strftime('%F %T')
        try:
            state['calendar'].update(src.calendar(day));state.pop('calendar_error',None)
        except Exception as exc:
            state['calendar_error']=error_text(exc)+'，暂按工作日轮询，休市日可能多查一次。'
    return state['calendar'].get(day,now.weekday()<5)


def ingest(state,job,code,data,stamp,triggers):
    previous=state[job].get(code)
    if job in ('ann','news'):
        olds={v['id']:v for v in (previous or [])}
        for event in sorted(data,key=lambda e:e['time']):
            if event['id'] in olds:continue
            olds[event['id']]=event
            if previous is None or event['time'][:10]<forward.ISSUED:continue
            if job=='ann' or event.get('major'):
                state['alerts'].append(dict(code=code,kind=job,seen=stamp,**event))
            if event.get('major'):
                triggers[code].append(JOBS[job]+'：'+event['title'])
            if job=='ann' and event.get('report'):
                state['pending_reports'][code]=event['time'][:10]
        state[job][code]=sorted(olds.values(),key=lambda e:e['time'],reverse=True)[:500]
    elif job=='fund':
        known={r['period']:r for r in (previous or [])}
        for row in data:
            period=row['period']
            if period not in known:
                known[period]=row
                if period>'20260930':triggers[code].append(f'{period} 新财报')
            else:
                # Preserve the first observed figures. Fill genuinely missing fields only.
                for k,v in row.items():
                    if known[period].get(k) is None and v is not None:known[period][k]=v
        state[job][code]=sorted(known.values(),key=lambda r:r['period'],reverse=True)
        if code in state['pending_reports'] and max(r['date'] for r in known.values())>=state['pending_reports'][code]:
            state['pending_reports'].pop(code)
    elif job=='quotes':
        today=stamp[:10]; hm=stamp[11:16]
        if state['calendar'].get(today) and hm>='09:35':
            stale=data['time'][:10]<today
            if '09:35'<=hm<='11:30' or '13:05'<=hm<='15:00':
                stale=stale or datetime.fromisoformat(stamp)-datetime.fromisoformat(data['time'])>timedelta(minutes=15)
            if stale:raise ValueError('报价滞后或停牌，保留上次有效数据')
        if previous and data['time']<previous['time']:raise ValueError('报价时间回退，已留用缓存')
        if abs(data['change'])>=5 and (not previous or abs(previous['change'])<5 or
            previous['change']*data['change']<0 or previous['time'][:10]!=data['time'][:10]):
            text=f"日涨跌触发 5% 观察线：{data['change']:+.2f}%"
            triggers[code].append(text)
            state['alerts'].append(dict(code=code,kind=job,seen=stamp,time=data['time'],title=text,major=True))
        state[job][code]=data
    else:
        if previous and max(data)<max(previous):raise ValueError('日线回退，已留用缓存')
        if state['calendar'].get(stamp[:10]) and stamp[11:16]>='16:30' and max(data)<stamp[:10]:
            raise ValueError('当日收盘数据还未到达或停牌，保留上次日线')
        state[job][code]=data
    state['checked'].setdefault(job,{})[code]=stamp


def analyse(state,code,stamp,reasons):
    """Reassess evidence and flag conflicting signals; a headline is never a financial result."""
    start=(datetime.fromisoformat(stamp)-timedelta(days=7)).isoformat(' ')
    items=[e for key in ('ann','news') for e in state[key].get(code,[]) if e['time']>=start and e.get('major')]
    risk=sum(e['label'] in ('风险词','多空混合') for e in items)
    pos=sum(e['label'] in ('积极词','多空混合') for e in items)
    q=state['quotes'].get(code,{})
    report=next(iter(state['fund'].get(code,[])),{})
    notes=[]
    if report:
        rev=report.get('revenue_yoy');net=report.get('net_profit_yoy');gm=report.get('gross_margin')
        notes.append(report['period']+' 累计：'+'，'.join(f'{label} {v:.2f}%' for label,v in [('营收同比',rev),('归母净利同比',net),('毛利率',gm)] if v is not None))
        if rev is not None and net is not None:
            notes.append('营收与利润同比均提升' if rev>0 and net>0 else '收入与利润有分化，需核对利润质量' if rev*net<0 else '关注盈利与收入压力')
    if risk:stance='优先核查风险'
    elif abs(q.get('change',0))>=5 and q['time']>=start:stance='关注价格异动'
    elif pos:stance='核实积极信号'
    elif items:stance='核查重大信息'
    else:stance='跟踪下一期披露'
    notes.append(f'近 7 天重点标题：风险词 {risk} 条，积极词 {pos} 条。标题不直接改变财报概率')
    old=next((e for e in reversed(state['views']) if e['code']==code),None)
    state['views'].append(dict(code=code,time=stamp,before=old['stance'] if old else '初次建立',stance=stance,
        reason='；'.join(reasons),detail='。'.join(notes)+'。'))


def pull(state,job,now,stamp,triggers):
    codes=list(C.UNIVERSE)+(list(C.BENCHMARKS) if job=='daily' else [])
    errors=[]
    with ThreadPoolExecutor(max_workers=4,thread_name_prefix='public-feed') as pool:
        pending={pool.submit(src.fetch,job,code,now):code for code in codes}
        for future in as_completed(pending):
            code=pending[future]
            try:
                data=future.result()
                ingest(state,job,code,data,stamp,triggers)
            except Exception as exc:
                errors.append(f'{code}：{error_text(exc)}')
    return sorted(errors)


def export(state,root):
    data={'预测跟踪.csv':forward.export(state['tasks'].values()).to_csv(index=False,lineterminator='\r\n')}
    for key,name in [('views','观点记录.csv'),('alerts','新增提醒.csv')]:
        out=io.StringIO();writer=csv.writer(out)
        fields=['time','code','before','stance','reason','detail'] if key=='views' else ['time','code','seen','kind','title','url']
        writer.writerow(['北京时间','证券代码','原关注点','新关注点','触发依据','复核说明'] if key=='views' else ['来源时间','证券代码','发现时间','类型','标题','网址'])
        for e in reversed(state[key]):
            values=[str(e.get(k,'')) for k in fields]
            writer.writerow([("'"+v if v.lstrip().startswith(('=','+','-','@')) else v) for v in values])
        data[name]=out.getvalue()
    for name,text in data.items():
        path=root/name;content=text.encode('utf-8-sig')
        if path.exists() and path.read_bytes()==content:continue
        temp=path.with_suffix('.'+uuid4().hex+'.tmp')
        try:
            temp.write_bytes(content);temp.replace(path)
        finally:temp.unlink(missing_ok=True)


def run(root=ROOT,now=None,only=None,manual=False):
    root=Path(root);root.mkdir(exist_ok=True,parents=True)
    now=now or clock();stamp=now.strftime('%F %T')
    with FileLock(str(root/'.sync.lock'),timeout=0):
        state=read(root);last_calendar=state.get('calendar_attempt')
        trading=is_trading(state,now)
        jobs=list(only) if only is not None else list(JOBS) if manual else due(state,now,trading)
        if not jobs and state.get('calendar_attempt')==last_calendar:return state
        triggers=defaultdict(list)
        if not state['views']:
            for code in C.UNIVERSE:triggers[code].append('建立跟踪基线')
        if state['tasks'] and {k:t['history'][0]['p'] for k,t in state['tasks'].items()}!={t['id']:t['p'] for t in forward.registered()}:
            raise ValueError('动态任务与初始登记不匹配，已停止本轮写入')
        before=dict(state['pending_reports'])
        for job in JOBS:
            if job=='fund' and state['pending_reports']!=before and job not in jobs:jobs.append(job)
            if job=='verify' and ('fund' in jobs or 'daily' in jobs or not state['tasks']):jobs.append('verify')
            if job not in jobs:continue
            info=state['jobs'].setdefault(job,{})
            if job=='verify':
                changes=forward.update(state,stamp)
                for code,lines in changes.items():triggers[code].extend(lines)
                errors=[]
            else:
                errors=pull(state,job,now,stamp,triggers)
                if len(errors)<len(C.UNIVERSE)+(2 if job=='daily' else 0):state['last_success']=stamp
            info.update(attempt=stamp,errors=errors)
            if not errors:info['ok']=stamp
        for code in C.UNIVERSE:
            previous=next((e for e in reversed(state['views']) if e['code']==code),None)
            if previous and 'verify' in jobs and previous['time'][:10]!=stamp[:10] and not triggers[code]:
                # Expire old headline signals even on quiet days. Record actual changes only.
                analyse(state,code,stamp,['每日复核：滚动 7 日信号'])
                if all(previous[k]==state['views'][-1][k] for k in ('stance','detail')):state['views'].pop()
            if triggers[code]:analyse(state,code,stamp,triggers[code])
        state['last_check']=stamp;state['alerts']=state['alerts'][-1000:]
        state.pop('export_error',None)
        save(root/STATE,state)
        try:export(state,root)
        except OSError:
            state['export_error']='CSV 正被占用或不可写，跟踪库已保存。请关闭表格后手动刷新。';save(root/STATE,state)
        return state


class Worker:
    """Lifecycle is the local Streamlit process, not an individual browser session."""
    def __init__(self):
        self.closed=False;self.busy=False;self.problem='';self.wakeup=threading.Event()
        self.thread=threading.Thread(target=self.loop,name='ThesisTracker-sync',daemon=True)
        self.thread.start()

    def loop(self):
        while not self.closed:
            manual=self.wakeup.is_set();self.wakeup.clear()
            try:
                state=read();now=clock();day=now.date().isoformat()
                if manual or due(state,now,state['calendar'].get(day,now.weekday()<5)) or (day not in state['calendar'] and
                    state.get('calendar_attempt','')<=(now-timedelta(hours=1)).strftime('%F %T')):
                    self.busy=True;run(manual=manual);self.problem=''
            except Timeout:pass
            except Exception as exc:self.problem='本轮同步失败，已保留上次数据：'+error_text(exc)
            finally:self.busy=False
            self.wakeup.wait(15)

    def stop(self):
        self.closed=True;self.wakeup.set()

    def request(self):
        if not self.busy:self.wakeup.set()


if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--refresh',action='store_true',help='立即同步全部来源')
    payload=run(manual=ap.parse_args().refresh)
    for key,info in payload['jobs'].items():print(JOBS[key],info.get('ok','尚未完整同步'),info['errors'])
    print('前瞻任务',len(payload['tasks']),'已验证',sum('outcome' in t for t in payload['tasks'].values()))
