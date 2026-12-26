"""Descriptive research analysis of existing frozen scores; no network/model calls.

Run from any directory: python analyze_frozen.py
Keep historical and controlled cohorts separate and compare only shared task IDs.
"""
from pathlib import Path
import csv, json, math, statistics, hashlib
from collections import defaultdict
ROOT=Path(__file__).resolve().parent
ARMS=('static','stateless','full','gated','adaptive')
COHORTS={'历史全量':('legacy_v4_combined',{'pro-static':'static','pro-stateless':'stateless','pro-full':'full','v1-shadow-gated':'gated','sim-adaptive':'adaptive'}),
         'V4受控试跑':('v4-bailian-pilot01-r01',{})}
def load_csv(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def mean(xs):
    return statistics.fmean(xs) if xs else None
def metrics(rs):
    if not rs:return None
    ps=[float(x['prob']) for x in rs]; ys=[int(x['outcome']) for x in rs]
    return dict(n=len(rs),brier=mean([(p-y)**2 for p,y in zip(ps,ys)]),
                accuracy=mean([int((p>=.5)==bool(y)) for p,y in zip(ps,ys)]),
                logloss=mean([-math.log(max(1e-15,p if y else 1-p)) for p,y in zip(ps,ys)]),
                positive_rate=mean(ys),mean_prob=mean(ps),mean_lead_days=mean([int(x['lead_days']) for x in rs]),
                n_neutral=sum(p==.5 for p in ps))
def paired(rows,arms,flt=lambda x:True):
    sets={a:{x['task_id']:x for x in rows if x['arm']==a and flt(x)} for a in arms}
    ids=sorted(set.intersection(*(set(s) for s in sets.values())))
    for id in ids:
        assert len({(s[id]['outcome'],s[id]['resolve_date']) for s in sets.values()})==1,(id,arms)
    out={a:metrics([sets[a][id] for id in ids]) for a in arms}
    return {'n':len(ids),'scores':out}
def analyze(root=ROOT):
    report={'description':'描述性复算；无新增实验。历史及V4各自独立，不拼接样本。0.5归入正类；Brier越低越好。','cohorts':{}}
    for name,(prefix,mapping) in COHORTS.items():
        d=root/'evaluation'/prefix
        ev=json.loads((d/'evaluation.json').read_text('utf-8-sig'))
        if ev.get('synthetic_only'):raise ValueError('synthetic cohort')
        rows=load_csv(d/'scores.csv')
        for r in rows:
            r['arm']=mapping.get(r['run'],r['run'].split('-')[-1])
            assert abs(float(r['brier_loss'])-(float(r['prob'])-int(r['outcome']))**2)<1e-10
        # Scores CSV is one row per arm/task/horizon.
        assert len({(r['arm'],r['task_id'],r['horizon']) for r in rows})==len(rows)
        final=[r for r in rows if r['horizon']=='final']
        C={'source':str(d.relative_to(root)),'scores_sha256':hashlib.sha256((d/'scores.csv').read_bytes()).hexdigest(),'n_declared':ev['task_count'],
           'n_settled':ev['settled_task_count'],'groups':{},'companies':{},'financial_metrics':{},'lead':{},'calibration':{},'updates':{},'cases':[]}
        C['groups']['共同任务']=paired(final,ARMS)
        C['groups']['动态全量']=paired(final,ARMS[1:])
        C['groups']['财务任务']=paired(final,ARMS,lambda r:r['category']=='fundamental')
        C['groups']['市场发行时']=paired(rows,ARMS[1:],lambda r:r['category']=='market' and r['horizon']=='issued')
        C['groups']['市场共同发行时']=paired(rows,ARMS,lambda r:r['category']=='market' and r['horizon']=='issued')
        C['groups']['动态市场最终（历史仅描述）']=paired(final,ARMS[1:],lambda r:r['category']=='market')
        for code in sorted({r['code'] for r in final}):
            C['companies'][code]=paired(final,ARMS,lambda r:r['code']==code)
        for metric in ('REV','GM','NP'):
            C['financial_metrics'][metric]=paired(final,ARMS,lambda r:r['category']=='fundamental' and r['task_id'].endswith('-'+metric))
        for h in ('first','lead90','lead60','lead30','lead20','lead7','final'):
            C['lead'][h]=paired(rows,ARMS,lambda r:r['category']=='fundamental' and r['horizon']==h)
        for a in ARMS:
            rr=[r for r in final if r['arm']==a and r['category']=='fundamental']
            bins=[]
            for lo,hi in [(0,.2),(.2,.4),(.4,.6),(.6,.8),(.8,1.00001)]:
                sel=[r for r in rr if lo<=float(r['prob'])<hi]
                if sel:bins.append({'lo':lo,'hi':min(hi,1),'n':len(sel),'mean_prob':mean([float(r['prob']) for r in sel]),'observed':mean([int(r['outcome']) for r in sel])})
            C['calibration'][a]=bins
        us=load_csv(d/'updates.csv')
        for r in ev['runs']:
            a=r['mode']
            C['updates'][a]={'n_updates':r['n_updates'],'n_nonzero':r['n_nonzero_updates'],'direction_accuracy':r['update_dir_acc'],'flips':r['flips'],'mean_abs_shift':r['mean_abs_shift'],'cost':r['cost'],'evidence':r['evidence'],'execution_kind':r['execution_kind']}
            m=metrics([x for x in final if x['arm']==a])
            assert m['n']==r['final']['n'] and abs(r['final']['brier']-m['brier'])<1e-12 and abs(r['final']['acc']-m['accuracy'])<1e-12
        by=defaultdict(dict)
        for r in rows:
            if r['category']=='fundamental' and r['horizon'] in ('first','final'):
                by[r['task_id']][(r['arm'],r['horizon'])]=r
        for id,rr in by.items():
            a=rr[('stateless','first')];b=rr[('stateless','final')]
            C['cases'].append(dict(task_id=id,code=b['code'],outcome=int(b['outcome']),first=float(a['prob']),final=float(b['prob']),first_asof=a['as_of'],final_asof=b['as_of'],resolve=b['resolve_date'],gain=float(a['brier_loss'])-float(b['brier_loss']),probabilities={arm:float(rr[(arm,'final')]['prob']) for arm in ARMS}))
        C['cases'].sort(key=lambda r:r['gain'],reverse=True)
        report['cohorts'][name]=C
    return report
if __name__=='__main__':
    report=analyze()
    out=ROOT/'evaluation'/'research_insights.json'
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Wrote',out)
    for k,c in report['cohorts'].items():
        print(k)
        for g,group in c['groups'].items():print(g,group['n'],{a:round(v['brier'],4) for a,v in group['scores'].items() if v})
        for m,g in c['financial_metrics'].items():print(m,g['n'],{a:round(v['brier'],4) for a,v in g['scores'].items() if v})
        print('companies',[(code,round(g['scores']['stateless']['brier'],4),round(g['scores']['full']['brier'],4),round(g['scores']['static']['brier'],4)) for code,g in c['companies'].items()])
        print('leads',[(h,g['n'],{a:round(v['brier'],4) for a,v in g['scores'].items() if v}) for h,g in c['lead'].items()])
        print('best/worst',c['cases'][0],c['cases'][-1])
