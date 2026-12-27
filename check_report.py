"""Recompute the report's paired comparisons from the original CSVs. Standard library only."""
import csv, json, statistics, re
from pathlib import Path
root=Path(__file__).resolve().parent
if __debug__ is False: raise RuntimeError("Do not use -O: assertions are required.")
def read(p):
    with p.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
def check():
    for batch in ('legacy_v4_combined','v4-bailian-pilot01-r01'):
        folder=root/'evaluation'/batch
        rows=read(folder/'scores.csv')
        assert len(set((x['run'],x['task_id'],x['horizon']) for x in rows))==len(rows)
        for x in rows:
            assert x['as_of'] < x['resolve_date'] and 0<=float(x['prob'])<=1 and x['outcome'] in ('0','1')
            assert abs((float(x['prob'])-int(x['outcome']))**2-float(x['brier_loss'])) < 1e-10
        final={}
        for x in rows:
            if x['horizon']=='final': final.setdefault(x['run'],{})[x['task_id']]=x
        ids=set.intersection(*(set(v) for v in final.values()))
        print(batch,len(rows),'score rows;',len(ids),'common tasks')
        assert len(final)==5 and len(ids)==(80 if batch.startswith('legacy') else 10)
        for t in ids: assert len({(v[t]['outcome'],v[t]['resolve_date']) for v in final.values()})==1
        summary=read(folder/'common_metrics.csv')
        for name,v in sorted(final.items()):
            loss=statistics.mean(float(v[t]['brier_loss']) for t in ids)
            correct=sum((float(v[t]['prob'])>=.5)==bool(int(v[t]['outcome'])) for t in ids)
            record=next(x for x in summary if x['arm']==name and x['horizon']=='final' and x['category']=='all')
            assert abs(loss-float(record['brier']))<1e-10 and correct==int(record['correct'])
            print(name,round(loss,6),correct)
        if batch.startswith('legacy'):
            files=list(root.glob('02_*/runs/pro-*/*/result.json'))
            n=0
            for file in files:
                archive=json.loads(file.read_text(encoding='utf-8-sig'))
                n+=len(archive['history'])
                last={r['task_id']:r for r in sorted(archive['history'],key=lambda r:r['as_of'])}
                for task,r in last.items():
                    later=final[file.parents[1].name][task]
                    assert r['as_of']==later['as_of'] and r['prob']==float(later['prob'])
            assert len(files)==24 and n==850
            print(len(files),'archives;',n,'forecast records')
            keys=[]
            for name in ['pro-stateless','pro-full']:
                updates=[x for x in read(folder/'updates.csv') if x['run']==name and x['task_id'] in ids]
                keys.append(sorted((x['task_id'],x['from'],x['to']) for x in updates))
                flips=[x for x in updates if (float(x['prev_prob'])>=.5)!=(float(x['prob'])>=.5)]
                good=sum((float(x['prob'])>=.5)==bool(int(x['outcome'])) for x in flips)
                print(name,'updates',len(updates),'flips',len(flips),'wrong to right',good,'right to wrong',len(flips)-good)
            assert keys[0]==keys[1] and len(keys[0])==251
        else:
            page=next(root.glob('ThesisTracker*html')).read_text(encoding='utf-8')
            cases=json.loads(re.search(r'id="data">(.*?)</script>',page,re.S)[1])
            for c in cases:
                x=final[batch+'-stateless'][c['id']]
                assert c['history'][-1]['prob']==float(x['prob']) and c['settlement']['outcome']==int(x['outcome'])
                print(c['id'],x['prob'],round(float(x['brier_loss']),4))
    print('Report checks passed')
if __name__=='__main__': check()
