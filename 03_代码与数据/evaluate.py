"""Shared scoring for the CLI, charts and dashboard. Keep old and new labels separate."""
import argparse
from collections import Counter, defaultdict
import json
import math
from statistics import mean
import config as C
from resolver import resolve_all_for_stock
import pdf_store as ps

LABELS={'verified':'通过','missing':'缺原文','unchecked':'未核验','mismatch':'不匹配','unreadable':'无法读取'}


def quote_text(counts):
    return ' · '.join(f'{v} {counts[k]}' for k,v in LABELS.items() if counts.get(k)) or '无引用'


def read(p):
    return json.loads(p.read_text('utf8'))


def load_run(name):
    folder=C.RUNS/name
    meta=read(folder/'meta.json')
    stocks={}
    for p in sorted(folder.glob('*/result.json')):
        d=read(p)
        if d['code']!=p.parent.name or any(d.get(k)!=meta.get(k) for k in ['mode','model','anonymize','dataset']):
            raise ValueError(f'{name}: 结果与批次配置不一致')
        if not d['history']: raise ValueError(f'{name}: 空结果')
        stocks[d['code']]=d
    if not stocks: raise ValueError(f'{name}: 尚无完整结果')
    if meta.get('dataset') and set(stocks)!=set(meta['codes']):
        raise ValueError(f'{name}: 仍有未完成公司，不纳入对比')
    return stocks


def resolved(d):
    return resolve_all_for_stock(d['code'],legacy=not d.get('dataset'),tasks=d['tasks'])


def group(d):
    tasks={t['task_id']:t for t in d['tasks']}
    groups=defaultdict(list)
    for h in sorted(d['history'],key=lambda h:h['as_of']):
        tid=h['task_id']; task=tasks[tid]
        if not task.get('start_date','')<=h['as_of']<task['resolve_date']:
            raise ValueError(f'{tid}: 预测超出允许时间')
        if not 0.01<=h['prob']<=.99 or not h['evidence'] or any(d['cited_evidence'][eid]['publish_date']>h['as_of'] for eid in h['evidence']):
            raise ValueError(f'{tid}: 概率或引用异常')
        groups[tid].append(h)
    return groups


def stats(rows, field='p'):
    if not rows: return dict(n=0,brier=None,acc=None,logloss=None)
    pairs=[(x[field],x['y']) for x in rows]
    return dict(n=len(rows),brier=round(mean((p-y)**2 for p,y in pairs),4),
        acc=round(mean((p>=.5)==y for p,y in pairs),4),
        logloss=round(mean(-math.log(p if y else 1-p) for p,y in pairs),4))


def collect(stocks,verify=True,*,settled=None):
    rows=[]; counts=Counter()
    for code,d in stocks.items():
        outcomes=resolved(d) if settled is None else settled[code]
        tasks={t['task_id']:t for t in d['tasks']}
        for tid,seq in group(d).items():
            r=outcomes[tid]
            if not r['resolved']: continue
            t=tasks[tid]
            changes=[round(b['prob']-a['prob'],4) for a,b in zip(seq,seq[1:])]
            flips=sum((a['prob']>=.5)!=(b['prob']>=.5) for a,b in zip(seq,seq[1:]))
            key=(tid,t['metric'],t['op'],t['threshold'],t.get('benchmark'),t.get('start_date'),t['resolve_date'],r['outcome'])
            rows.append(dict(key=key,code=code,task_id=tid,cat=t['category'],p=seq[-1]['prob'],first=seq[0]['prob'],
                             y=r['outcome'],flips=flips,changes=changes))
        if verify:
            counts.update(ps.evidence_status(ev) for ev in d['cited_evidence'].values())
        else:
            counts['unchecked'] += len(d['cited_evidence'])
    return rows,dict(counts)


def summarize(name, stocks, rows, counts):
    d=next(iter(stocks.values()))
    changes=[dp for row in rows for dp in row['changes']]
    directed=[dp*(1 if row['y'] else -1) for row in rows for dp in row['changes'] if abs(dp)>=.01]
    fund=[x for x in rows if x['cat']=='fundamental']
    market=[x for x in rows if x['cat']=='market']
    return dict(run_name=name,mode=d['mode'],model=d['model'],anonymize=d['anonymize'],n_stocks=len(stocks),
        dataset=d.get('dataset') or 'legacy',first=stats(rows,'first'),final=stats(rows),fund=stats(fund),
        market=stats(market),market_first=stats(market,'first'),fund_first=stats(fund,'first'),
        flips=sum(r['flips'] for r in rows),mean_abs_shift=round(mean(map(abs,changes)),4) if changes else 0,
        n_updates=len(changes),n_nonzero_updates=len(directed),
        n_correct_updates=sum(v>0 for v in directed),
        update_dir_acc=round(mean(v>0 for v in directed),4) if directed else None,
        mean_aligned_shift=round(mean(directed),4) if directed else None,
        quote_counts=counts,quote_verified=quote_text(counts))


def compare(names,verify_quotes=True,common_only=False,category=None):
    data=[]
    for name in names:
        stocks=load_run(name)
        rows,counts=collect(stocks,verify_quotes)
        data.append((name,stocks,[r for r in rows if not category or r['cat']==category],counts))
    return align(data,common_only)


def align(data,common_only):
    versions = {result.get('dataset') or 'legacy' for _, stocks, _, _ in data for result in stocks.values()}
    if len(versions) > 1:
        raise ValueError('数据版本不一致，请分别评测历史批次和首次披露批次')
    shared=set.intersection(*[{r['key'] for r in rows} for _,_,rows,_ in data]) if data else set()
    reports=[]
    for name,stocks,rows,counts in data:
        common=[r for r in rows if r['key'] in shared]
        report=summarize(name,stocks,common if common_only else rows,counts)
        report.update(common=stats(common),common_first=stats(common,'first'))
        reports.append(report)
    return reports


def evaluate_run(run_name,verify_quotes=True):
    return compare([run_name],verify_quotes)[0]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('runs',nargs='+')
    parser.add_argument('--no-quote-check',action='store_true')
    args=parser.parse_args()
    reports=compare(args.runs,not args.no_quote_check)
    print('批次 | 全量 N / Brier | 共同 N / Brier | 行情首次 → 最终 | 翻转 / 更新方向准确率 | 全批次引用')
    for r in reports:
        print(r['run_name'],r['final']['n'],r['final']['brier'],r['common']['n'],r['common']['brier'],
              r['market_first']['brier'],r['market']['brier'],r['flips'],r['update_dir_acc'],r['quote_verified'])
    (C.RUNS/'eval_summary.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),'utf8')

if __name__=='__main__': main()

