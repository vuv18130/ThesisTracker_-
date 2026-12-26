"""Offline adaptive counterfactual. Uses independent probabilities, never outcomes."""
import json
from copy import deepcopy
import config as C
from evaluate import load_run
from records import action,save


def simulate(d,hard=.8,soft=.6):
    if d['mode']!='stateless' or not 0<=hard<=1 or not 0<=soft<=1:
        raise ValueError('仅支持独立重估数据以及 0–1 权重')
    source=C.event_dir(legacy=not d.get('dataset'))
    s=json.loads((source/f"{d['code']}.json").read_text('utf8'))
    weights={e['event_id']:hard if any(doc['category'] in {'一季报','半年报','三季报','年报'} for doc in e['docs']) else soft for e in s['events']}
    copy=deepcopy(d); mem={}
    copy['history'].sort(key=lambda item:item['as_of'])
    for h in copy['history']:
        tid=h['task_id'];prev=mem.get(tid);raw=h['prob']
        w=1 if prev is None else weights[h['event_id']]
        prob=raw if prev is None else round((1-w)*prev+w*raw,4)
        h.update(prev_prob=prev,prob=prob,action=action(prev,prob),alpha=w,independent_prob=raw)
        mem[tid]=prob
    copy.update(mode='adaptive',model='离线模拟 · '+d['model'],usage=dict(calls=0,prompt_tokens=0,completion_tokens=0),
                elapsed_sec=0,simulation=True,weights=dict(hard=hard,soft=soft))
    return copy


def metadata(simulated):
    result=next(iter(simulated.values()))
    return dict(run_name='sim-adaptive',mode='adaptive',model=result['model'],codes=sorted(simulated),
                anonymize=result['anonymize'],simulation=True,source='pro-stateless',weights=result['weights'],
                **({'dataset': result['dataset']} if result.get('dataset') else {}))


def build():
    stocks=load_run('pro-stateless')
    folder=C.RUNS/'sim-adaptive'
    simulated={code:simulate(d) for code,d in stocks.items()}
    for code,result in simulated.items():
        (folder/code).mkdir(parents=True,exist_ok=True)
        save(folder/code/'result.json',result)
    save(folder/'meta.json',metadata(simulated))

if __name__=='__main__': build()
