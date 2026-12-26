"""Prospective register: a transparent frequency baseline, never a backtest run."""
from collections import defaultdict
from functools import lru_cache
import csv
import json
from decimal import Decimal
import pandas as pd
import config as C
from resolver import _nice_pct
from views import pct

ISSUED='2026-12-25'
PRICE_END='2026-12-18'
PERIODS={'20261231':'2026 年报','20270331':'2027 一季报','20270630':'2027 半年报',
         '20270930':'2027 前三季度','20271231':'2027 年报','2027-EX20':'2027 年初行情'}
METRICS={'revenue_yoy':('REV','累计营收同比'),'gross_margin':('GM','累计销售毛利率'),
         'net_profit_yoy':('NP','累计归母净利同比')}
REGISTER=C.DATA/'forward_2027.json'


@lru_cache(maxsize=1)
def base():
    series=defaultdict(list)
    with (C.DATA/'first_disclosure.csv').open(encoding='utf-8-sig') as file:
        for row in csv.DictReader(file):
            if row['period']<='20260930' and row['announce_date']<=ISSUED:
                series[row['code']].append(dict(period=row['period'],date=row['announce_date'],
                    **{k:float(row[k]) for k in METRICS}))
    for code in C.UNIVERSE:
        series[code].sort(key=lambda r:r['period'])
        if len(series[code])!=8 or series[code][-1]['period']!='20260930':
            raise ValueError(f'{code} 首次披露基线不完整')
    return series


def benchmark(code):
    return 'sh000688' if C.UNIVERSE[code]['board']=='科创板' else 'sh000300'


def estimate(rows,period,metric,threshold):
    # Matching cumulative periods and recent observations form a union, not a multiset.
    known=sorted((r for r in rows if r['period']<period and r.get(metric) is not None),key=lambda r:r['period'])
    same=[r for r in known if r['period'][4:]==period[4:]][-2:]
    selected={r['period']:r[metric] for r in known[-4:]+same}
    n=len(selected); k=sum(v>threshold for v in selected.values())
    # A distant report is given a weaker prior than the immediately upcoming one.
    index=lambda q: int(q[:4])*4+int(q[4:6])//3
    distance=max(1,index(period)-index(known[-1]['period']))
    prior=1+(distance-1)*.5
    return dict(p=round((k+prior)/(n+2*prior),4),k=k,n=n,prior=prior,
                basis='、'.join(sorted(selected)),last=known[-1]['period'],last_value=known[-1][metric])


def closes(symbol):
    with (C.RAW/'prices'/f'{symbol}.csv').open(encoding='utf-8-sig') as file:
        return {r['date']:float(r['close']) for r in csv.DictReader(file) if r['date']<=PRICE_END}


def excess(stock,index,start,end):
    # Compare gross returns by cross multiplication so identical gains are never a win.
    a,b,c,d=map(lambda v:Decimal(str(v)),(stock[end],stock[start],index[end],index[start]))
    return float((a*d-b*c)*100/(b*d))


def seeds():
    result=[]
    for code,meta in C.UNIVERSE.items():
        rows=base()[code];anchor=rows[-1]
        limits={'revenue_yoy':_nice_pct(max(-30,min(80,anchor['revenue_yoy'])),5),
                'gross_margin':_nice_pct(anchor['gross_margin'],2),
                'net_profit_yoy':_nice_pct(max(-30,min(100,anchor['net_profit_yoy'])),10)}
        for period,label in PERIODS.items():
            if period=='2027-EX20':continue
            for metric,(short,name) in METRICS.items():
                threshold=limits[metric]
                result.append(dict(code=code,id=f'{code}-F-{period}-{short}',period=period,issued=ISSUED,
                    metric=metric,threshold=threshold,claim=f'{label} · {name} > {threshold:g}%',
                    **estimate(rows,period,metric,threshold)))
        idx=benchmark(code); stock=closes(code); index=closes(idx); days=sorted(stock.keys() & index.keys())
        if len(days)<241 or days[-1]!=PRICE_END:raise ValueError(f'{code} 行情基线不完整')
        k=sum(excess(stock,index,days[i-20],days[i])>0 for i in range(len(days)-1,len(days)-241,-20))
        result.append(dict(code=code,id=code+'-M-2027-EX20',period='2027-EX20',metric='excess_ret_20d',
            threshold=0,issued=ISSUED,benchmark=idx,p=round((k+1)/14,4),k=k,n=12,prior=1,
            basis=days[-241]+' 至 '+days[-1],claim=f'2027 年首个共同交易日收盘起，20 个交易日跑赢{C.BENCHMARKS[idx]}'))
    return result


def registered():
    rows=json.loads(REGISTER.read_text('utf8'))
    if len(rows)!=128 or len({r['id'] for r in rows})!=128:raise ValueError('前瞻登记表不完整')
    return rows


def describe(t):
    sample='不重叠的 20 日区间' if t.get('benchmark') else '可比报告期'
    return (f"{t['n']} 个{sample}中 {t['k']} 个达标。按 ({t['k']} + {t['prior']:g}) / "
            f"({t['n']} + {2*t['prior']:g}) 平滑，估计为 {pct(t['p'])}。样本：{t['basis']}。")


def resolve(t,value,day,stamp,source):
    # Only observations actually logged before the outcome date are eligible for scoring.
    eligible=[h for h in t['history'] if h['time'][:10]<day]
    if not eligible:raise ValueError('没有验证日前的登记概率')
    p=eligible[-1]['p'];y=int(value>t['threshold'])
    t.update(actual=round(value,6),outcome=y,resolve_date=day,checked_at=stamp,source=source,
             scored_p=p,brier=round((p-y)**2,8),first_brier=round((t['history'][0]['p']-y)**2,8))


def update(state,stamp):
    today=stamp[:10]; changes=defaultdict(list)
    if not state['tasks']:
        for t in registered():
            t['history']=[dict(time=ISSUED,p=t['p'],basis=t['basis'],reason='登记初始概率')]
            state['tasks'][t['id']]=t
    for t in state['tasks'].values():
        if 'outcome' in t:continue
        code=t['code']; period=t['period'];metric=t['metric']
        if 'benchmark' in t:
            stock=state['daily'].get(code,{}); index=state['daily'].get(t['benchmark'],{})
            days=sorted(d for d in stock.keys() & index.keys() if '2027-01-01'<=d<=today)
            # Never substitute a truncated rolling series for the start of the year.
            if len(days)<21 or days[0]>'2027-01-15':continue
            a,b=days[0],days[20]
            resolve(t,excess(stock,index,a,b),b,stamp,f'腾讯日线 · {a} 至 {b}')
        else:
            reports=[r for r in state['fund'].get(code,[]) if r['date']<=today and r['period']>'20260930']
            target=next((r for r in reports if r['period']==period),None)
            if target:
                if target.get(metric) is None:continue
                resolve(t,target[metric],target['date'],stamp,'东方财富业绩报表 · '+period)
            else:
                prior=[r for r in reports if r['period']<period and r.get(metric) is not None]
                if prior:
                    pred=estimate(base()[code]+prior,period,metric,t['threshold'])
                    if pred['basis']!=t['basis']:
                        before=t['p'];t.update(pred)
                        t['history'].append(dict(time=stamp,p=t['p'],basis=t['basis'],reason='纳入先前报告期的实际披露'))
                        if t['p']!=before:changes[code].append(f"{t['claim']}：{pct(before)} → {pct(t['p'])}")
                continue
        changes[code].append(f"{t['claim']}：验证{'成立' if t['outcome'] else '不成立'}")
    return changes


def export(rows):
    return pd.DataFrame([dict(任务编号=t['id'],公司=C.UNIVERSE[t['code']]['name'],证券代码=t['code'],报告期或窗口=PERIODS[t['period']],
        命题=t['claim'],登记日=t['issued'],首次概率=t['history'][0]['p'] if 'history' in t else t['p'],当前概率=t['p'],
        计算依据=describe(t),验证日=t.get('resolve_date'),实际值=t.get('actual'),单位='百分点' if 'benchmark' in t else '%',
        标签=t.get('outcome'),计分概率=t.get('scored_p'),首次Brier=t.get('first_brier'),最终Brier=t.get('brier'),依据来源=t.get('source')) for t in rows])


def recent(df=None):
    if df is None:df=pd.read_csv(C.RUNS/'figures/明细/scores.csv',dtype={'证券代码':str})
    df=df[df['批次']=='pro-full']
    return pd.concat([df[df['任务编号'].str.endswith('20260930-REV')],
        df[df['类别']=='行情'].sort_values('验证日').groupby('证券代码').tail(1)]).sort_values('验证日',ascending=False)
